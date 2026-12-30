/* Shared headless core for the research loop. READ ONLY research code: no
 * browser, no page, no bot state, no real orders.
 *
 * One cost core for both rule families:
 *   * the loss calculator (calcTrade) is a line-by-line copy of
 *     ledger.calc_trade: size = risk amount / stop distance (fees included),
 *     cut to the leverage ceiling, the cash and the 1.6x liquidation gap;
 *   * fees: taker 0.10% / maker 0.10% entry, exit always taker 0.10% + measured
 *     slippage (1.55 bps default); maker entry is a limit at the signal close and fills only if
 *     a later candle trades through it within 3 candles;
 *   * funding: 8% a year on the borrowed part (notional - margin).
 * The constants below are checked against config.py by tests/test_research_loop.py.
 *
 * Rule maths is not written a second time:
 *   * trend rule: docs/backtest-engine.js (the backtest page engine) supplies
 *     evaluateEntry, evaluateExit, stopFor, ruleProfile and decodeSeries;
 *   * day rule: daytrade.py ported here (dayFilterSide, dayTrigger, dayStopFor,
 *     ...) and checked against Python daytrade.simulate on the same candles.
 *
 * Candle data comes from the cached files in data/backtest/ (15m and 4h CSV)
 * and docs/data/backtest/ (4h and daily page files).
 */
'use strict';

const fs = require('fs');
const path = require('path');
const BT = require(path.join(__dirname, '..', 'docs', 'backtest-engine.js'));

const ROOT = path.join(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'data', 'backtest');
const PAGE_DIR = path.join(ROOT, 'docs', 'data', 'backtest');

// Same numbers as config.py / fees.py (checked by tests).
const TAKER_FEE = 0.0010;
const MAKER_FEE = 0.0010;
const SLIPPAGE = 0.000155;
const FUNDING_RATE_ANNUAL = 0.08;
const LIQ_GAP = 1.6;
const LIQ_STOP_FRACTION = 0.6;
const MAKER_FILL_CANDLES = 3;
const STARTING_BALANCE = 10000.0;
const QTY_DECIMALS = 8;

const DAY_MS = 900;
const H4_MS = 4 * 3600;
const DAY_CONFIRM_ENTRY_BARS = 4;
const DAY_FRESH_BREAKOUT_4H = 20;
const DAY_FRESH_WINDOW_15M = 24;

// Market -> cached series files.
const DAY_PAIRS = [
  { pair: 'BTC/USD', key: 'BTCUSD' },
  { pair: 'ETH/USD', key: 'ETHUSD' },
  { pair: 'XRP/USD', key: 'XRPUSD' }
];
const ORB_SERIES = [
  { pair: 'EUR/USD', key: 'EURUSD', spread_pips: 0.8 },
  { pair: 'GBP/USD', key: 'GBPUSD', spread_pips: 1.2 },
  { pair: 'USD/JPY', key: 'USDJPY', spread_pips: 1.0 }
];
const XSEC_COINS = [
  { key: 'ADA/USD', file: 'ADAUSD_15.csv' },
  { key: 'AVAX/USD', file: 'AVAXUSD_15.csv' },
  { key: 'BCH/USD', file: 'BCHUSD_15.csv' },
  { key: 'DOGE/USD', file: 'DOGEUSD_15.csv' },
  { key: 'DOT/USD', file: 'DOTUSD_15.csv' },
  { key: 'LINK/USD', file: 'LINKUSD_15.csv' },
  { key: 'LTC/USD', file: 'LTCUSD_15.csv' },
  { key: 'SOL/USD', file: 'SOLUSD_15.csv' },
  { key: 'BTC/USD', file: 'BTCUSD_15.csv' },
  { key: 'XRP/USD', file: 'XRPUSD_15.csv' }
];
const XSEC_DAY_SEC = 86400;
const XSEC_REQUIRED_BARS = 96; // complete 24h UTC day of 15m bars
const XSEC_FILTER_DAYS = 200;

// Derivative-signal families: three coins only (funding/OI files exist for these).
const DERIV_SERIES = [
  { key: 'BTC/USD', file: 'btc-1d.json', tag: 'BTC' },
  { key: 'ETH/USD', file: 'eth-1d.json', tag: 'ETH' },
  { key: 'XRP/USD', file: 'xrp-1d.json', tag: 'XRP' }
];
const CARRY_HOLD_DAYS = { '1': 1, '3': 3, '7': 7 };

const TREND_SERIES = {
  crypto: {
    '4h': [
      { pair: 'BTC/USD', file: 'btc-4h.json' },
      { pair: 'ETH/USD', file: 'eth-4h.json' },
      { pair: 'XRP/USD', file: 'xrp-4h.json' }
    ],
    '1d': [
      { pair: 'BTC/USD', file: 'btc-1d.json' },
      { pair: 'ETH/USD', file: 'eth-1d.json' },
      { pair: 'XRP/USD', file: 'xrp-1d.json' }
    ]
  },
  stock: { '1d': [{ pair: 'NVDA', file: 'nvda-1d.json' }] },
  forex: { '1d': [{ pair: 'EUR/USD', file: 'eurusd-1d.json' }] }
};

function floorQty(qty) {
  const f = Math.pow(10, QTY_DECIMALS);
  return Math.floor(qty * f) / f;
}

function liquidationPrice(side, entryPrice, leverage) {
  const lev = Number(leverage || 1.0);
  if (lev <= 1.0 || !entryPrice || entryPrice <= 0) { return null; }
  if (side === 'short') { return entryPrice * (1.0 + 1.0 / lev); }
  return entryPrice * (1.0 - 1.0 / lev);
}

/* ledger.risk_amount_for: dollar amount or percent of equity. */
function riskAmountFor(equity, riskMode, riskValue) {
  equity = Math.max(0.0, Number(equity || 0.0));
  const mode = String(riskMode || 'pct').toLowerCase();
  const value = Number(riskValue);
  if (mode === 'usd') { return Math.min(value, equity); }
  return equity * value;
}

/* ledger.calc_trade port. Same steps, same order, same rounding. */
function calcTrade(opts) {
  const exitFeeRate = opts.exitFeeRate === undefined || opts.exitFeeRate === null ? TAKER_FEE : opts.exitFeeRate;
  const fundingRate = opts.fundingRate === undefined ? FUNDING_RATE_ANNUAL : opts.fundingRate;
  const side = opts.side || 'long';
  const out = {
    skip: true, reason: '', side: side, entry: opts.entry, stop: opts.stop,
    stop_distance: 0.0, stop_distance_pct: 0.0, risk_mode: opts.riskMode, risk_setting: opts.riskValue,
    risk_amount: 0.0, risk_planned: 0.0, qty: 0.0, notional: 0.0, margin: 0.0, borrowed: 0.0,
    leverage_set: Number(opts.leverage || 1.0), leverage_max: Number(opts.leverageMax || 0.0),
    leverage_used: 1.0, leverage_capped: false, liq_capped: false,
    liquidation_price: null, liq_distance: 0.0, liq_distance_pct: 0.0, liq_gap: null,
    entry_fee: 0.0, exit_fee_est: 0.0, round_trip_fee: 0.0, funding_est_per_day: 0.0,
    funding_rate_annual: fundingRate, risk_after: 0.0, equity: Number(opts.equity || 0.0)
  };
  const entry = Number(opts.entry);
  const stop = Number(opts.stop);
  if (!isFinite(entry) || !isFinite(stop)) { out.reason = 'No valid entry or stop price.'; return out; }
  if (entry <= 0 || stop <= 0 || stop === entry) { out.reason = 'No valid entry or stop price.'; return out; }
  if (side === 'long' && stop > entry) { out.reason = 'Stop price is above the entry of a long.'; return out; }
  if (side === 'short' && stop < entry) { out.reason = 'Stop price is below the entry of a short.'; return out; }
  const sign = side === 'long' ? 1.0 : -1.0;
  const stopDist = Math.abs(entry - stop);
  const exitSlippage = Number(opts.exitSlippage || 0.0);
  const feeRate = Number(opts.feeRate);
  const stopFill = stop * (1.0 - exitSlippage * sign);
  const lossPerUnit = Math.abs(entry - stopFill) + entry * feeRate + stopFill * exitFeeRate;
  out.stop_distance = stopDist;
  out.stop_distance_pct = stopDist / entry * 100.0;
  const planned = riskAmountFor(opts.equity, opts.riskMode, opts.riskValue);
  out.risk_planned = planned;
  if (lossPerUnit <= 0 || planned <= 0) { out.reason = 'The risk amount is zero, so no trade is possible.'; return out; }
  const levSet = Math.max(1.0, Number(opts.leverage || 1.0));
  const levMax = opts.leverageMax ? Number(opts.leverageMax) : levSet;
  const levCap = Math.max(1.0, Math.min(levSet, levMax));
  const levCapped = levCap < levSet - 1e-9;

  let liqCapped = false;
  let levUsed = levCap;
  if (levUsed > 1.0) {
    const levAllowed = Math.min(entry / (LIQ_GAP * stopDist), LIQ_STOP_FRACTION * entry / stopDist);
    if (levAllowed < levUsed - 1e-9) {
      liqCapped = true;
      levUsed = Math.max(1.0, Math.floor(levAllowed * 100.0) / 100.0);
    }
  }
  out.leverage_set = levSet;
  out.leverage_max = levMax;
  out.leverage_used = levUsed;
  out.leverage_capped = levCapped;
  out.liq_capped = liqCapped;

  const cash = Number(opts.cash || 0.0);
  const qtyRisk = planned / lossPerUnit;
  const notionalRisk = qtyRisk * entry;
  const maxNotional = Math.min(cash / (1.0 / levUsed + feeRate), cash * levMax);
  let notional = Math.min(notionalRisk, maxNotional);
  const qty = floorQty(notional / entry);
  if (qty <= 0 || notional <= 0 || cash <= 0) {
    out.reason = 'Not enough cash: the smallest whole unit needs more margin than the $' +
      cash.toFixed(2) + ' available at ' + levUsed + 'x.';
    return out;
  }
  notional = qty * entry;
  const margin = notional / levUsed;
  const borrowed = notional - margin;
  const entryFee = notional * feeRate;
  const exitFeeEst = qty * stop * exitFeeRate;
  const roundTripFee = entryFee + exitFeeEst;
  const liq = liquidationPrice(side, entry, levUsed);
  const liqDist = liq ? Math.abs(entry - liq) : 0.0;
  const riskAfter = qty * lossPerUnit;
  if (riskAfter > planned * 1.000001 && notionalRisk <= maxNotional) {
    out.reason = 'Risk amount is smaller than one unit at the stop.';
    return out;
  }
  out.skip = false;
  out.qty = qty;
  out.notional = notional;
  out.margin = margin;
  out.borrowed = borrowed;
  out.liquidation_price = liq;
  out.liq_distance = liqDist;
  out.liq_distance_pct = liq ? liqDist / entry * 100.0 : 0.0;
  out.liq_gap = liq && stopDist > 0 ? liqDist / stopDist : null;
  out.entry_fee = entryFee;
  out.exit_fee_est = exitFeeEst;
  out.round_trip_fee = roundTripFee;
  out.funding_est_per_day = borrowed * fundingRate / 365.0;
  out.risk_amount = planned;
  out.risk_after = riskAfter;
  out.capped_by_leverage = notional < notionalRisk - 1e-9;
  out.reason = out.capped_by_leverage ? 'Size cut to fit ' + levUsed + 'x leverage and the cash available.' : '';
  return out;
}

/* ------------------------------------------------------------------------- */
/* Day trading rules (port of daytrade.py)                                   */
/* ------------------------------------------------------------------------- */

function dayFilterSide(candles4h, maPeriod, slopeLb, end) {
  const n = end === undefined || end === null ? candles4h.length : Math.min(Math.trunc(end), candles4h.length);
  const need = maPeriod + slopeLb + 1;
  if (n < need) {
    return { side: null, close: null, ma: null, ma_prev: null, up: false, down: false,
             reason: 'Not enough 4h history: need ' + need + ' closed 4h candles, have ' + n + '.' };
  }
  const close = candles4h[n - 1].c;
  let sum = 0;
  for (let k = n - maPeriod; k < n; k++) { sum += candles4h[k].c; }
  const ma = sum / maPeriod;
  let sumPrev = 0;
  for (let k = n - maPeriod - slopeLb; k < n - slopeLb; k++) { sumPrev += candles4h[k].c; }
  const maPrev = sumPrev / maPeriod;
  const up = close > ma && ma > maPrev;
  const down = close < ma && ma < maPrev;
  const side = up ? 'long' : (down ? 'short' : null);
  const pClose = BT._fmtPrice(close), pMa = BT._fmtPrice(ma);
  let reason;
  if (up) {
    reason = '4h filter UP: close ' + pClose + ' is above the ' + maPeriod + '-bar average ' + pMa +
      ', and the average is rising (was ' + BT._fmtPrice(maPrev) + ' ' + slopeLb + ' bars ago).';
  } else if (down) {
    reason = '4h filter DOWN: close ' + pClose + ' is below the ' + maPeriod + '-bar average ' + pMa +
      ', and the average is falling (was ' + BT._fmtPrice(maPrev) + ' ' + slopeLb + ' bars ago).';
  } else {
    reason = '4h filter flat: close ' + pClose + ', ' + maPeriod + '-bar average ' + pMa +
      ' (was ' + BT._fmtPrice(maPrev) + ' ' + slopeLb + ' bars ago). No day trade.';
  }
  return { side: side, close: close, ma: ma, ma_prev: maPrev, up: up, down: down, reason: reason };
}

/* daytrade.atr(candles, period, end): ATR over the last `period` candles ending at index end-1. */
function dayAtr(candles, period, end) {
  const n = end === undefined || end === null ? candles.length : end;
  if (period <= 0 || n < period + 1) { return null; }
  let total = 0.0;
  for (let k = n - period; k < n; k++) {
    const h = candles[k].h, l = candles[k].l, pc = candles[k - 1].c;
    total += Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
  }
  return total / period;
}

function min15mCandles(breakout, pullback, atrPeriod) {
  return Math.max(breakout + 1, 2 * pullback + 1, (atrPeriod || 14) + 1);
}

/* daytrade.trigger port on closed 15m candles up to index `end - 1`. */
function dayTrigger(candles15, breakout, pullback, atrPeriod, end) {
  const n = end === undefined || end === null ? candles15.length : Math.min(Math.trunc(end), candles15.length);
  const need = min15mCandles(breakout, pullback, atrPeriod);
  if (n < need) {
    return { long: false, short: false, prior_high: null, prior_low: null, pullback_long: false,
             pullback_short: false, swing_low: null, swing_high: null, atr: null,
             close: n ? candles15[n - 1].c : null };
  }
  const sig = candles15[n - 1];
  let priorHigh = -Infinity, priorLow = Infinity;
  for (let k = n - 1 - breakout; k < n - 1; k++) {
    if (candles15[k].h > priorHigh) { priorHigh = candles15[k].h; }
    if (candles15[k].l < priorLow) { priorLow = candles15[k].l; }
  }
  let dipLow = Infinity, dipHigh = -Infinity, olderLow = Infinity, olderHigh = -Infinity;
  for (let k = n - 1 - pullback; k < n - 1; k++) {
    if (candles15[k].l < dipLow) { dipLow = candles15[k].l; }
    if (candles15[k].h > dipHigh) { dipHigh = candles15[k].h; }
  }
  for (let k = n - 1 - 2 * pullback; k < n - 1 - pullback; k++) {
    if (candles15[k].l < olderLow) { olderLow = candles15[k].l; }
    if (candles15[k].h > olderHigh) { olderHigh = candles15[k].h; }
  }
  const pullDip = dipLow < olderLow;
  const pullBounce = dipHigh > olderHigh;
  return {
    long: pullDip && sig.c > priorHigh, short: pullBounce && sig.c < priorLow,
    prior_high: priorHigh, prior_low: priorLow, pullback_long: pullDip, pullback_short: pullBounce,
    swing_low: dipLow, swing_high: dipHigh, atr: dayAtr(candles15, atrPeriod || 14, n), close: sig.c
  };
}

/* daytrade.stop_for port: 1.5 x ATR or the swing beyond the entry when further. */
function dayStopFor(side, entry, atrValue, stopAtr, swing) {
  if (entry === null || entry === undefined || entry <= 0 || !atrValue || atrValue <= 0) { return null; }
  if (side === 'long') {
    let stop = entry - Number(stopAtr) * atrValue;
    if (swing !== null && swing !== undefined && swing < stop) { stop = Number(swing); }
    return stop > 0 && stop < entry ? stop : null;
  }
  if (side === 'short') {
    let stop = entry + Number(stopAtr) * atrValue;
    if (swing !== null && swing !== undefined && swing > stop) { stop = Number(swing); }
    return stop > entry ? stop : null;
  }
  return null;
}

function dayStopForSignal(side, entry, trg, stopAtr) {
  if (!trg) { return null; }
  const swing = side === 'long' ? trg.swing_low : trg.swing_high;
  return dayStopFor(side, entry, trg.atr, stopAtr, swing);
}

function dayFreshBreakoutSide(candles4h, k, fltSide, lookback) {
  if (k === null || k === undefined || k < 0 || k < lookback) { return null; }
  const bar = candles4h[k];
  let priorHi = -Infinity, priorLo = Infinity;
  for (let j = k - lookback; j < k; j++) {
    if (candles4h[j].h > priorHi) { priorHi = candles4h[j].h; }
    if (candles4h[j].l < priorLo) { priorLo = candles4h[j].l; }
  }
  if (fltSide === 'long' && bar.c > priorHi) { return 'long'; }
  if (fltSide === 'short' && bar.c < priorLo) { return 'short'; }
  return null;
}

/* daytrade._h4_index: for each 15m bar, the last 4h bar closed by its close. */
function h4Index(bars15, bars4) {
  const closes4 = new Array(bars4.length);
  for (let i = 0; i < bars4.length; i++) { closes4[i] = bars4[i].t + H4_MS; }
  const out = new Array(bars15.length);
  let k = -1;
  for (let i = 0; i < bars15.length; i++) {
    const closeT = bars15[i].t + DAY_MS;
    while (k + 1 < closes4.length && closes4[k + 1] <= closeT) { k++; }
    out[i] = k;
  }
  return out;
}

const DAY_TARGET_MULTS = { target_1_5: 1.5, 'target_1.5': 1.5, target_2: 2.0, target_3: 3.0 };
const DAY_TIME_BARS = { time_8: 8, time_16: 16, time_32: 32 };
const DAY_EXIT_MODES = ['filter_flip', 'target_1.5', 'target_2', 'target_3', 'trail_4h', 'time_8', 'time_16', 'time_32'];

/* Port of daytrade.simulate. One pair, one start balance, one position at a time.
 * confirm_candles: 0 = enter on the trigger candle (current entry), 2 = confirm2.
 * risk fixed by caller (defaults: $250 per trade, leverage 2, ceiling 50). */
function simulateDay(params, bars15, bars4, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const filterMa = p.filter_ma, slopeLb = p.filter_slope_lb, breakout = p.breakout, pullback = p.pullback;
  const stopAtr = p.stop_atr, atrPeriod = p.atr_period, confirmCandles = p.confirm_candles;
  const exitMode = p.exit_mode, feeMode = p.fee_mode;
  const lev = opts.leverage === undefined ? 2.0 : Number(opts.leverage);
  const levMax = opts.leverageMax === undefined ? 50.0 : Number(opts.leverageMax);
  const riskMode = opts.riskMode || 'usd';
  const riskValue = opts.riskValue === undefined ? 250.0 : opts.riskValue;
  const startingBalance = opts.startingBalance === undefined ? STARTING_BALANCE : Number(opts.startingBalance);
  const makerWait = MAKER_FILL_CANDLES;
  const confirmEntryBars = opts.confirmEntryBars || DAY_CONFIRM_ENTRY_BARS;
  const freshLookback = opts.freshBreakout4h || DAY_FRESH_BREAKOUT_4H;
  const freshWindow = opts.freshWindow15m || DAY_FRESH_WINDOW_15M;
  const pair = opts.pair || 'BTC/USD';
  if (lev < 1.0) { throw new Error('leverage must be at least 1'); }
  if (DAY_EXIT_MODES.indexOf(exitMode) < 0) { throw new Error('unknown exit_mode ' + JSON.stringify(exitMode)); }
  if (!(confirmCandles >= 0 && confirmCandles <= DAY_CONFIRM_ENTRY_BARS)) { throw new Error('bad confirm_candles'); }
  const makerEntry = feeMode === 'maker';
  // Cost overrides are used only by the robustness attack. The defaults are
  // the same fee constants as always (never lowered).
  const takerFee = opts.takerFee === undefined ? TAKER_FEE : Number(opts.takerFee);
  const makerFee = opts.makerFee === undefined ? MAKER_FEE : Number(opts.makerFee);
  const slippage = opts.slippage === undefined ? SLIPPAGE : Number(opts.slippage);
  const feeRate = makerEntry ? makerFee : takerFee;

  const h4At = h4Index(bars15, bars4);
  const first15OfK4 = {};
  for (let i = 0; i < h4At.length; i++) {
    if (first15OfK4[h4At[i]] === undefined) { first15OfK4[h4At[i]] = i; }
  }
  let flt = { side: null, up: false, down: false, reason: 'No 4h history yet.' };
  let lastK4 = -2;
  let freshSide = null, freshFirstI = null;

  let cash = startingBalance;
  let pos = null;
  let pending = null;
  let confirm = null;
  const trades = [];
  let peak = startingBalance, maxDd = 0.0, held = 0, total = 0;
  let pendingPlaced = 0, pendingFilled = 0, pendingCancelled = 0;
  let skippedCount = 0;
  let prevTs = null;
  let lastBar = null;

  function accrueFunding(ts) {
    if (pos === null || !pos.borrowed) { return; }
    const dt = Math.max(0, ts - pos.funding_ts);
    if (dt <= 0) { return; }
    const cost = pos.borrowed * FUNDING_RATE_ANNUAL * dt / (365.0 * 86400.0);
    if (cost > 0) {
      cash -= cost;
      pos.funding += cost;
      pos.funding_ts = ts;
    }
  }

  function equityAt(price) {
    if (pos === null) { return cash; }
    const dir = pos.side === 'long' ? 1.0 : -1.0;
    return cash + pos.margin + dir * pos.qty * (price - pos.entry);
  }

  function closePos(sidePrice, ts, kind, reason, feeSlip) {
    const slip = feeSlip === false ? 0.0 : slippage;
    let fill, gross;
    if (pos.side === 'long') {
      fill = sidePrice * (1.0 - slip);
      gross = pos.qty * (fill - pos.entry);
    } else {
      fill = sidePrice * (1.0 + slip);
      gross = pos.qty * (pos.entry - fill);
    }
    const exitFee = pos.qty * fill * takerFee;
    cash += pos.margin + gross - exitFee;
    const pnl = gross - pos.entry_fee - exitFee - pos.funding;
    trades.push({
      pair: pair, side: pos.side, entry_t: pos.entry_t, exit_t: ts,
      entry_price: pos.entry, exit_price: fill, qty: pos.qty,
      notional: pos.qty * pos.entry, leverage: pos.leverage_used, margin: pos.margin,
      liquidation_price: pos.liq, stop: pos.stop, pnl: pnl,
      pnl_pct: pos.margin ? pnl / pos.margin * 100.0 : 0.0,
      fees: pos.entry_fee + exitFee, funding: pos.funding,
      exit_kind: kind, exit_reason: reason, bars: pos.bars,
      entry_mode: makerEntry ? 'maker' : 'taker',
      risk_amount: pos.risk_after, stop_distance: pos.stop_distance, liq_gap: pos.liq_gap
    });
    pos = null;
  }

  function tryOpen(bar, side, entryPrice, trg, ts, reason, fillKind) {
    const stop = dayStopForSignal(side, entryPrice, trg, stopAtr);
    if (stop === null) {
      skippedCount++;
      return false;
    }
    const eq = equityAt(bar.c);
    const calc = calcTrade({
      equity: eq, cash: cash, entry: entryPrice, stop: stop, feeRate: feeRate, side: side,
      leverage: lev, leverageMax: levMax, riskMode: riskMode, riskValue: riskValue,
      exitSlippage: slippage, exitFeeRate: takerFee, fundingRate: FUNDING_RATE_ANNUAL
    });
    if (calc.skip) {
      skippedCount++;
      return false;
    }
    cash -= calc.margin + calc.entry_fee;
    pos = {
      side: side, qty: calc.qty, entry: entryPrice, entry_t: ts, stop: stop,
      stop_distance: calc.stop_distance, risk_after: calc.risk_after,
      entry_fee: calc.entry_fee, margin: calc.margin, borrowed: calc.borrowed,
      liq: calc.liquidation_price, liq_gap: calc.liq_gap, leverage_used: calc.leverage_used,
      funding: 0.0, funding_ts: ts, bars: 0, entry_reason: reason, entry_kind: fillKind, trail: stop
    };
    return true;
  }

  for (let i = 0; i < bars15.length; i++) {
    const bar = bars15[i];
    const ts = bar.t + DAY_MS;
    if (ts <= startTs) { continue; }
    if (ts > endTs) { break; }
    lastBar = bar;
    if (prevTs !== null) { accrueFunding(ts); }
    prevTs = ts;
    total++;
    const k4 = h4At[i];
    const new4h = k4 !== lastK4;
    if (new4h) {
      flt = k4 >= 0 ? dayFilterSide(bars4, filterMa, slopeLb, k4 + 1)
        : { side: null, up: false, down: false, reason: 'No 4h history yet.' };
      lastK4 = k4;
      freshSide = k4 >= 0 ? dayFreshBreakoutSide(bars4, k4, flt.side, freshLookback) : null;
      freshFirstI = first15OfK4[k4];
    }

    // 1) manage an open position through this candle
    if (pos !== null) {
      held++;
      pos.bars++;
      const side = pos.side;
      const longSide = side === 'long';
      const stop = pos.stop, liq = pos.liq;
      if (longSide) {
        if (liq && liq > stop && (bar.o <= liq || bar.l <= liq)) {
          closePos(liq, ts, 'liquidation', 'Liquidation: price hit the liquidation price before the stop.', false);
        }
        if (pos !== null) {
          if (bar.o <= stop) { closePos(bar.o, ts, 'stop_gap', 'Hard stop hit at the open (gap below the stop).'); }
          else if (bar.l <= stop) { closePos(stop, ts, 'stop', 'Hard stop hit.'); }
        }
      } else {
        if (liq && liq < stop && (bar.o >= liq || bar.h >= liq)) {
          closePos(liq, ts, 'liquidation', 'Liquidation: price hit the liquidation price before the stop.', false);
        }
        if (pos !== null) {
          if (bar.o >= stop) { closePos(bar.o, ts, 'stop_gap', 'Hard stop hit at the open (gap above the stop).'); }
          else if (bar.h >= stop) { closePos(stop, ts, 'stop', 'Hard stop hit.'); }
        }
      }
      if (pos !== null) {
        if (Object.prototype.hasOwnProperty.call(DAY_TARGET_MULTS, exitMode)) {
          const mult = DAY_TARGET_MULTS[exitMode];
          const target = longSide ? pos.entry + mult * pos.stop_distance : pos.entry - mult * pos.stop_distance;
          if ((longSide && bar.o >= target) || (!longSide && bar.o <= target)) {
            closePos(bar.o, ts, 'target', 'Profit target hit at the open (' + mult + 'x the stop distance).');
          } else if ((longSide && bar.h >= target) || (!longSide && bar.l <= target)) {
            closePos(target, ts, 'target', 'Profit target hit (' + mult + 'x the stop distance).');
          }
        } else if (exitMode === 'trail_4h') {
          if (new4h && k4 >= 0) {
            const b4 = bars4[k4];
            if (longSide) { pos.trail = Math.max(pos.trail, b4.l); }
            else { pos.trail = Math.min(pos.trail, b4.h); }
          }
          const trail = pos.trail;
          if (longSide) {
            if (bar.o <= trail) { closePos(bar.o, ts, 'trail', 'Trailing stop hit at the open (follows the 4h structure).'); }
            else if (bar.l <= trail) { closePos(trail, ts, 'trail', 'Trailing stop hit (follows the 4h structure).'); }
          } else {
            if (bar.o >= trail) { closePos(bar.o, ts, 'trail', 'Trailing stop hit at the open (follows the 4h structure).'); }
            else if (bar.h >= trail) { closePos(trail, ts, 'trail', 'Trailing stop hit (follows the 4h structure).'); }
          }
        } else if (Object.prototype.hasOwnProperty.call(DAY_TIME_BARS, exitMode)) {
          if (pos.bars >= DAY_TIME_BARS[exitMode]) {
            closePos(bar.c, ts, 'time', 'Time exit after ' + DAY_TIME_BARS[exitMode] + ' closed 15m candles.');
          }
        } else if (flt.side !== side) {
          closePos(bar.c, ts, 'filter_flip', '4h filter no longer allows a ' + side + '. Closed at the 15m close.');
        }
      }
      const eqNow = equityAt(bar.c);
      if (eqNow > peak) { peak = eqNow; }
      const dd = peak > 0 ? (peak - eqNow) / peak * 100.0 : 0.0;
      if (dd > maxDd) { maxDd = dd; }
      continue;
    }

    // 2) a maker limit order waits for a fill or expires
    if (pending !== null) {
      if (i > pending.signal_i) {
        const hit = pending.side === 'long' ? bar.l <= pending.limit : bar.h >= pending.limit;
        if (hit) {
          pendingFilled++;
          const ok = tryOpen(bar, pending.side, pending.limit, pending.trg, ts, pending.reason, 'maker_limit');
          pending = null;
          if (!ok) { continue; }
          continue;
        }
        if (i >= pending.signal_i + makerWait) {
          pendingCancelled++;
          pending = null;
        }
      }
      continue;
    }

    // 2b) confirm: wait for the confirmation closes after a trigger (confirm_candles >= 1)
    if (confirm !== null) {
      if (i > confirm.signal_i) {
        const cside = confirm.side, ref = confirm.ref;
        const okConfirm = cside === 'long' ? bar.c > ref : bar.c < ref;
        if (!okConfirm || flt.side !== cside || i > confirm.signal_i + confirmEntryBars) {
          confirm = null;
        } else {
          confirm.count++;
          if (confirm.count >= confirmCandles) {
            confirm = null;
            const trg = dayTrigger(bars15, breakout, pullback, atrPeriod, i + 1);
            const reason = flt.reason + ' 15m trigger ' + cside.toUpperCase() + ' confirmed by ' + confirmCandles +
              ' closes beyond ' + BT._fmtPrice(ref) + '; entry on close ' + BT._fmtPrice(bar.c) + '.';
            if (makerEntry) {
              pending = { side: cside, limit: bar.c, signal_i: i, trg: trg, reason: reason };
              pendingPlaced++;
            } else {
              const entry = cside === 'long' ? bar.c * (1.0 + slippage) : bar.c * (1.0 - slippage);
              tryOpen(bar, cside, entry, trg, ts, reason, 'taker_market');
            }
          }
        }
      }
      continue;
    }

    // 3) new signal on this closed 15m candle
    if (flt.side === null) { continue; }
    const trg = dayTrigger(bars15, breakout, pullback, atrPeriod, i + 1);
    const side = flt.side;
    if (!((side === 'long' && trg.long) || (side === 'short' && trg.short))) { continue; }
    if (!trg.atr || trg.atr <= 0) { continue; }
    const reason = flt.reason + ' 15m trigger ' + (side === 'long' ? 'LONG' : 'SHORT') + ' on close ' +
      BT._fmtPrice(bar.c) + '.';
    if (confirmCandles >= 1) {
      confirm = { side: side, ref: bar.c, signal_i: i, count: 0 };
      continue;
    }
    if (makerEntry) {
      pending = { side: side, limit: bar.c, signal_i: i, trg: trg, reason: reason };
      pendingPlaced++;
      continue;
    }
    const entry = side === 'long' ? bar.c * (1.0 + slippage) : bar.c * (1.0 - slippage);
    tryOpen(bar, side, entry, trg, ts, reason, 'taker_market');
  }

  // close anything still open at the last candle in this block (no peeking past endTs)
  if (pos !== null) {
    closePos(lastBar.c, lastBar.t + DAY_MS, 'end_of_data', 'Still open at the end of the test.', true);
  }

  // summary (same field names as daytrade._summarise)
  let wins = 0, losses = 0, gp = 0, gl = 0, feesTotal = 0, fundingTotal = 0;
  const exitKinds = {};
  for (const t of trades) {
    if (t.pnl > 0) { wins++; gp += t.pnl; } else { losses++; gl += -t.pnl; }
    feesTotal += t.fees;
    fundingTotal += t.funding;
    exitKinds[t.exit_kind] = (exitKinds[t.exit_kind] || 0) + 1;
  }
  return {
    pair: pair, leverage: lev, entry_mode: makerEntry ? 'maker' : 'taker',
    trades: trades.length, wins: wins, losses: losses,
    win_rate_pct: trades.length ? wins / trades.length * 100.0 : null,
    avg_win: wins ? gp / wins : 0.0, avg_loss: losses ? gl / losses : 0.0,
    return_pct: (cash / startingBalance - 1.0) * 100.0, final_equity: cash,
    max_drawdown_pct: maxDd, fees_paid: feesTotal, funding_paid: fundingTotal,
    profit_factor: gl > 0 ? gp / gl : null,
    exposure_pct: total ? held / total * 100.0 : 0.0,
    exit_kinds: exitKinds,
    maker_orders_placed: pendingPlaced, maker_orders_filled: pendingFilled,
    maker_orders_cancelled: pendingCancelled, skipped_trades: skippedCount,
    exit_mode: exitMode, entry_rule: confirmCandles >= 1 ? ('confirm' + confirmCandles) : 'current',
    leverage_max: levMax, risk_mode: riskMode, risk_value: riskValue,
    trade_log: opts.track ? trades.slice() : undefined
  };
}

/* ------------------------------------------------------------------------- */
/* Plain trend rule (long only) on the backtest-engine rule maths             */
/* ------------------------------------------------------------------------- */

/* Precompute the entry signal, ATR and exit-break arrays for one symbol and
 * one set of rule numbers. The sums use the same order of addition as
 * docs/backtest-engine.js (smaAt, atrAt) so a signal is the same as
 * evaluateEntry / evaluateExit. tests/test_research_loop.py checks the arrays
 * against those functions on cached candles. */
function trendArrays(bars, rp) {
  const n = bars.length;
  const maP = rp.ma_period, brk = rp.breakout, slopeLb = rp.slope_lb;
  const atrP = rp.atr_period || 14, exitMa = rp.exit_ma;
  const closes = new Float64Array(n);
  for (let i = 0; i < n; i++) { closes[i] = bars[i].c; }
  const entryOk = new Uint8Array(n);
  const entryAtr = new Float64Array(n);
  const exitBroken = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    let ma = 0, maPrev = 0;
    if (i + 1 >= maP) {
      for (let k = i - maP + 1; k <= i; k++) { ma += closes[k]; }
      ma /= maP;
    }
    if (i - slopeLb + 1 >= maP) {
      for (let k = i - slopeLb - maP + 1; k <= i - slopeLb; k++) { maPrev += closes[k]; }
      maPrev /= maP;
    }
    if (i >= atrP) {
      let s = 0;
      for (let k = i - atrP + 1; k <= i; k++) {
        const h = bars[k].h, l = bars[k].l, pc = bars[k - 1].c;
        s += Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
      }
      entryAtr[i] = s / atrP;
    }
    let priorHigh = -Infinity;
    if (i >= brk + 1) {
      for (let k = i - brk; k <= i - 1; k++) { if (bars[k].h > priorHigh) { priorHigh = bars[k].h; } }
    }
    if (i >= Math.max(maP + slopeLb, brk + 1, atrP + 1) &&
        closes[i] > ma && closes[i] > priorHigh && ma > maPrev) {
      entryOk[i] = 1;
    }
    if (i + 1 >= exitMa) {
      let se = 0;
      for (let k = i - exitMa + 1; k <= i; k++) { se += closes[k]; }
      if (closes[i] < se / exitMa) { exitBroken[i] = 1; }
    }
  }
  return { entryOk: entryOk, entryAtr: entryAtr, exitBroken: exitBroken };
}

/* Port of bt_engine.simulate with the shared calculator, maker entry and
 * funding, so the research trend family uses one cost core with the day rule.
 * opts.cache (optional) keeps the per-symbol signal arrays across the tune and
 * prove calls of the same variant. */
function simulateTrend(params, seriesList, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const startingBalance = opts.startingBalance === undefined ? STARTING_BALANCE : Number(opts.startingBalance);
  const leverage = opts.leverage === undefined ? 1.0 : Number(opts.leverage);
  const levMax = opts.leverageMax === undefined ? 1.0 : Number(opts.leverageMax);
  const riskPct = opts.riskPct === undefined ? 0.01 : Number(opts.riskPct);
  const makerEntry = p.fee_mode === 'maker';
  // Cost overrides are used only by the robustness attack. The defaults are
  // the same fee constants as always (never lowered).
  const takerFee = opts.takerFee === undefined ? TAKER_FEE : Number(opts.takerFee);
  const makerFee = opts.makerFee === undefined ? MAKER_FEE : Number(opts.makerFee);
  const slippage = opts.slippage === undefined ? SLIPPAGE : Number(opts.slippage);
  const feeRate = makerEntry ? makerFee : takerFee;
  const cache = opts.cache || null;

  const rp = BT.ruleProfile({
    entry_ma: p.entry_ma, exit_ma: p.exit_ma, breakout: p.breakout, slope_lb: p.slope_lb,
    stop_mode: 'atr', stop_value: p.stop_atr, atr_period: p.atr_period, risk_pct: riskPct
  });
  const exitMa = rp.exit_ma;

  const prep = {}, keys = [];
  for (const s of seriesList) {
    const bars = s.bars.slice().sort(function (a, b) { return a.t - b.t; });
    const index = {};
    for (let k = 0; k < bars.length; k++) { index[bars[k].t] = k; }
    const ck = [s.key, rp.ma_period, rp.exit_ma, rp.breakout, rp.slope_lb, rp.atr_period].join('|');
    const arr = cache && cache[ck] ? cache[ck] : trendArrays(bars, rp);
    if (cache) { cache[ck] = arr; }
    prep[s.key] = { label: s.label || s.key, bars: bars, index: index, arr: arr };
    keys.push(s.key);
  }
  const tsSet = {}, tsList = [];
  for (const key of keys) {
    for (const b of prep[key].bars) {
      if (b.t >= startTs && b.t <= endTs && !tsSet[b.t]) { tsSet[b.t] = 1; tsList.push(b.t); }
    }
  }
  tsList.sort(function (a, b) { return a - b; });

  let cash = startingBalance;
  const positions = {};
  const pending = {};
  const lastClose = {};
  const trades = [];
  const curve = [];
  let peak = startingBalance, maxDd = 0.0, heldSlots = 0, totalSlots = 0;
  let lastTs = null;

  function equityValue() {
    let eq = cash;
    for (const key of Object.keys(positions)) {
      const pos = positions[key];
      eq += pos.margin + pos.qty * (lastClose[key] - pos.entry_price);
    }
    return eq;
  }

  function accrueFunding(ts) {
    for (const key of Object.keys(positions)) {
      const pos = positions[key];
      if (!pos.borrowed || !pos.funding_ts) { continue; }
      const dt = Math.max(0, ts - pos.funding_ts);
      if (dt <= 0) { continue; }
      const cost = pos.borrowed * FUNDING_RATE_ANNUAL * dt / (365.0 * 86400.0);
      if (cost > 0) { cash -= cost; pos.funding += cost; }
      pos.funding_ts = ts;
    }
  }

  function closePos(key, price, ts, kind, reason) {
    const pos = positions[key];
    const gross = pos.qty * (price - pos.entry_price);
    const exitFee = pos.qty * price * takerFee;
    cash += pos.margin + gross - exitFee;
    const pnl = gross - pos.entry_fee - exitFee - pos.funding;
    trades.push({
      symbol: key, label: prep[key].label, side: 'long', entry_t: pos.entry_time, exit_t: ts,
      entry_price: pos.entry_price, exit_price: price, qty: pos.qty, pnl: pnl,
      pnl_pct: pos.margin ? pnl / pos.margin * 100.0 : 0.0,
      fees: pos.entry_fee + exitFee, funding: pos.funding, exit_kind: kind,
      bars: pos.bars, stop: pos.stop, leverage: pos.leverage_used
    });
    delete positions[key];
  }

  function openPos(key, price, ts, stop, atr, ev, reason) {
    const calc = calcTrade({
      equity: equityValue(), cash: cash, entry: price, stop: stop, feeRate: feeRate, side: 'long',
      leverage: leverage, leverageMax: levMax, riskMode: 'pct', riskValue: riskPct,
      exitSlippage: slippage, exitFeeRate: takerFee, fundingRate: FUNDING_RATE_ANNUAL
    });
    if (calc.skip) { return false; }
    cash -= calc.margin + calc.entry_fee;
    positions[key] = {
      qty: calc.qty, entry_price: price, entry_fee: calc.entry_fee, stop: stop,
      margin: calc.margin, borrowed: calc.borrowed, leverage_used: calc.leverage_used,
      funding: 0.0, funding_ts: ts, entry_time: ts, bars: 0, entry_reason: reason
    };
    return true;
  }

  for (const t of tsList) {
    if (lastTs !== null) { accrueFunding(t); }
    lastTs = t;
    for (const key of keys) {
      const pr = prep[key];
      const idx = pr.index[t];
      if (idx === undefined) { continue; }
      const bars = pr.bars;
      const bar = bars[idx];
      const arr = pr.arr;
      lastClose[key] = bar.c;
      totalSlots++;
      const pos = positions[key];

      if (pos) {
        heldSlots++;
        pos.bars++;
        const stop = pos.stop;
        if (bar.o <= stop) {
          closePos(key, bar.o * (1.0 - slippage), t, 'stop_gap', 'Hard stop hit at the open.');
        } else if (bar.l <= stop) {
          closePos(key, stop * (1.0 - slippage), t, 'stop', 'Hard stop hit.');
        } else if (arr.exitBroken[idx]) {
          closePos(key, bar.c * (1.0 - slippage), t, 'trend_break',
            'Candle closed below the ' + exitMa + '-bar average.');
        }
      }

      if (!positions[key] && pending[key]) {
        // maker limit at an earlier signal close: fill if this candle trades through it
        const pend = pending[key];
        if (bar.l <= pend.limit) {
          if (openPos(key, pend.limit, t, pend.stop, pend.atr, pend.ev, pend.reason)) {
            delete pending[key];
            positions[key].bars = idx - pend.signal_i - 1;
          } else {
            delete pending[key];
          }
        } else if (idx >= pend.signal_i + MAKER_FILL_CANDLES) {
          delete pending[key];
        }
      }

      if (!positions[key] && !pending[key] && idx >= Math.max(p.entry_ma + p.slope_lb, p.breakout + 1)) {
        if (arr.entryOk[idx]) {
          const atr = arr.entryAtr[idx];
          const ev = { ok: true, atr: atr, reason: 'Trend up on close ' + BT._fmtPrice(bar.c) + '.' };
          if (makerEntry) {
            const limit = bar.c;
            const stop = BT.stopFor(rp, limit, atr);
            if (stop !== null) {
              pending[key] = { limit: limit, stop: stop, atr: atr, ev: ev, signal_i: idx, reason: ev.reason };
            }
          } else {
            const price = bar.c * (1.0 + slippage);
            const stop = BT.stopFor(rp, price, atr);
            if (stop !== null) { openPos(key, price, t, stop, atr, ev, ev.reason); }
          }
        }
      }
    }
    const eq = equityValue();
    if (eq > peak) { peak = eq; }
    const dd = peak > 0 ? (peak - eq) / peak * 100.0 : 0.0;
    if (dd > maxDd) { maxDd = dd; }
    if (opts.track) { curve.push({ t: t, e: eq }); }
  }

  for (const key of Object.keys(positions)) {
    closePos(key, lastClose[key] * (1.0 - slippage), lastTs, 'end_of_data', 'Still open at the end of the test.');
  }
  for (const key of Object.keys(pending)) { delete pending[key]; }
  if (opts.track && curve.length) { curve.push({ t: lastTs, e: cash }); }

  let wins = 0, losses = 0, gp = 0, gl = 0, feesTotal = 0;
  const exitKinds = {};
  for (const tr of trades) {
    if (tr.pnl > 0) { wins++; gp += tr.pnl; } else { losses++; gl += -tr.pnl; }
    feesTotal += tr.fees;
    exitKinds[tr.exit_kind] = (exitKinds[tr.exit_kind] || 0) + 1;
  }
  return {
    pair: keys.join('+'), leverage: leverage, entry_mode: makerEntry ? 'maker' : 'taker',
    trades: trades.length, wins: wins, losses: losses,
    win_rate_pct: trades.length ? wins / trades.length * 100.0 : null,
    avg_win: wins ? gp / wins : 0.0, avg_loss: losses ? gl / losses : 0.0,
    return_pct: (cash / startingBalance - 1.0) * 100.0, final_equity: cash,
    max_drawdown_pct: maxDd, fees_paid: feesTotal, funding_paid: 0.0,
    profit_factor: gl > 0 ? gp / gl : null,
    exposure_pct: totalSlots ? heldSlots / totalSlots * 100.0 : 0.0,
    exit_kinds: exitKinds, exit_mode: 'trend_break', entry_rule: 'breakout',
    leverage_max: levMax, risk_mode: 'pct', risk_value: riskPct,
    trade_log: opts.track ? trades.slice() : undefined,
    equity_curve: opts.track ? curve : undefined
  };
}

/* ------------------------------------------------------------------------- */
/* Regime rule (hold while the daily close is above the N-day average)        */
/* ------------------------------------------------------------------------- */

/* Long only, 1x, full equity (all cash), no stop: buy when the daily close is
 * above the N-day moving average, stay long while the close stays above the
 * average (less the exit band), sell at the close when it closes below it.
 * Taker: entry at the signal close + 0.05% slippage, 0.40% fee; exit always
 * taker 0.40% + 0.05% slippage. Maker: limit at the signal close, 0.16% fee,
 * no entry slippage; fills only if a later daily low trades through the limit
 * within 3 daily candles (else cancelled). One position at a time. */
function simulateRegime(params, bars, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const pair = opts.pair || 'BTC/USD';
  const startingBalance = opts.startingBalance === undefined ? STARTING_BALANCE : Number(opts.startingBalance);
  const maDays = Number(p.ma_days);
  const band = Number(p.band_pct || 0) / 100.0;
  const makerEntry = p.fee_mode === 'maker';
  // Cost overrides are used only by the robustness attack. The defaults are
  // the same fee constants as always (never lowered).
  const takerFee = opts.takerFee === undefined ? TAKER_FEE : Number(opts.takerFee);
  const makerFee = opts.makerFee === undefined ? MAKER_FEE : Number(opts.makerFee);
  const slippage = opts.slippage === undefined ? SLIPPAGE : Number(opts.slippage);
  const entryFeeRate = makerEntry ? makerFee : takerFee;

  const list = bars.filter(function (b) { return b.t <= endTs; }).sort(function (a, b) { return a.t - b.t; });
  const closes = new Float64Array(list.length);
  for (let i = 0; i < list.length; i++) { closes[i] = list[i].c; }

  let cash = startingBalance;
  let pos = null;      // {qty, entry, entryFee, entry_t, bars}
  let pending = null;  // {limit, signal_i}
  const trades = [];
  const curve = [];
  let peak = startingBalance, maxDd = 0.0, held = 0, total = 0;
  let lastBar = null, lastTs = null;

  function sell(price, ts, kind) {
    const fill = price * (1.0 - slippage);
    const proceeds = pos.qty * fill * (1.0 - takerFee);
    cash += proceeds;
    const pnl = proceeds - (pos.qty * pos.entry + pos.entryFee);
    trades.push({
      pair: pair, side: 'long', entry_t: pos.entry_t, exit_t: ts,
      entry_price: pos.entry, exit_price: fill, qty: pos.qty, pnl: pnl,
      fees: pos.entryFee + pos.qty * fill * takerFee, funding: 0.0,
      exit_kind: kind, bars: pos.bars
    });
    pos = null;
  }

  for (let i = 0; i < list.length; i++) {
    const bar = list[i];
    if (bar.t < startTs) { continue; }
    if (bar.t > endTs) { break; }
    const above = i + 1 >= maDays;
    let ma = null;
    if (above) {
      let s = 0;
      for (let k = i - maDays + 1; k <= i; k++) { s += closes[k]; }
      ma = s / maDays;
    }
    lastBar = bar;
    lastTs = bar.t;
    total++;
    if (pos) { held++; pos.bars++; }

    // 1) exit: the daily close is below the average (less the exit band)
    if (pos && ma !== null && bar.c < ma * (1.0 - band)) {
      sell(bar.c, bar.t, 'below_average');
    }

    // 2) a maker limit order waits for a fill or expires
    if (pending) {
      if (bar.l <= pending.limit) {
        if (pos === null) {
          const price = pending.limit;
          const qty = floorQty(cash / (price * (1.0 + entryFeeRate)));
          if (qty > 0) {
            const notional = qty * price;
            const entryFee = notional * entryFeeRate;
            cash -= notional + entryFee;
            pos = { qty: qty, entry: price, entryFee: entryFee, entry_t: bar.t, bars: i - pending.signal_i - 1 };
          }
        }
        pending = null;
      } else if (i >= pending.signal_i + MAKER_FILL_CANDLES) {
        pending = null;
      }
    }

    // 3) entry: flat, no pending order, and the close is above the average
    if (pos === null && pending === null && ma !== null && bar.c > ma) {
      if (makerEntry) {
        pending = { limit: bar.c, signal_i: i };
      } else {
        const price = bar.c * (1.0 + slippage);
        const qty = floorQty(cash / (price * (1.0 + entryFeeRate)));
        if (qty > 0) {
          const notional = qty * price;
          const entryFee = notional * entryFeeRate;
          cash -= notional + entryFee;
          pos = { qty: qty, entry: price, entryFee: entryFee, entry_t: bar.t, bars: 0 };
        }
      }
    }

    const eq = pos ? cash + pos.qty * bar.c : cash;
    if (eq > peak) { peak = eq; }
    const dd = peak > 0 ? (peak - eq) / peak * 100.0 : 0.0;
    if (dd > maxDd) { maxDd = dd; }
    if (opts.track) { curve.push({ t: bar.t, e: eq }); }
  }

  if (pos && lastBar) { sell(lastBar.c, lastTs, 'end_of_data'); }
  if (opts.track && curve.length) { curve.push({ t: lastTs, e: cash }); }

  let wins = 0, losses = 0, gp = 0, gl = 0, feesTotal = 0;
  const exitKinds = {};
  for (const t of trades) {
    if (t.pnl > 0) { wins++; gp += t.pnl; } else { losses++; gl += -t.pnl; }
    feesTotal += t.fees;
    exitKinds[t.exit_kind] = (exitKinds[t.exit_kind] || 0) + 1;
  }
  return {
    pair: pair, leverage: 1.0, entry_mode: makerEntry ? 'maker' : 'taker',
    trades: trades.length, wins: wins, losses: losses,
    win_rate_pct: trades.length ? wins / trades.length * 100.0 : null,
    avg_win: wins ? gp / wins : 0.0, avg_loss: losses ? gl / losses : 0.0,
    return_pct: (cash / startingBalance - 1.0) * 100.0, final_equity: cash,
    max_drawdown_pct: maxDd, fees_paid: feesTotal, funding_paid: 0.0,
    profit_factor: gl > 0 ? gp / gl : null,
    exposure_pct: total ? held / total * 100.0 : 0.0,
    exit_kinds: exitKinds, exit_mode: 'below_average', entry_rule: 'above_average',
    leverage_max: 1.0, risk_mode: 'none', risk_value: null,
    trade_log: opts.track ? trades.slice() : undefined,
    equity_curve: opts.track ? curve : undefined
  };
}

/* ------------------------------------------------------------------------- */
/* Forex opening range breakout (ORB) rule                                    */
/* ------------------------------------------------------------------------- */

/* One pair: same rule as bt_engine.simulate_orb / docs/backtest-engine.js.
 * Each pair has its own $10,000 wallet, 1% risk to the stop, 1x leverage cap
 * (existing cash / liquidation checks), no taker fee: cost is the fixed spread
 * estimate per pair (ask = bid + spread) plus 0.05% slippage per fill. */
function simulateOrb(params, series, startTs, endTs, opts) {
  opts = opts || {};
  var btOpts = {};
  if (opts.slippage !== undefined) { btOpts.slippage = opts.slippage; }
  if (opts.spread_mult !== undefined) { btOpts.spread_mult = opts.spread_mult; }
  var res = BT.simulateOrb([series], params, startTs, endTs, btOpts);
  var st = res.stats;
  var pair = series.pair || series.label || series.key;
  return {
    pair: pair, key: series.key, trades: st.trades, wins: st.wins, losses: st.losses,
    win_rate_pct: st.win_rate_pct, avg_win: st.avg_win, avg_loss: st.avg_loss,
    return_pct: st.total_return_pct, final_equity: st.final_equity,
    max_drawdown_pct: st.max_drawdown_pct, fees_paid: 0.0, funding_paid: 0.0,
    profit_factor: st.profit_factor, exposure_pct: st.exposure_pct,
    exit_kinds: st.exit_kinds, skips: st.skips, days_considered: st.days_considered,
    skipped_total: st.skipped_total,
    trade_log: res.trades.slice(),
    equity_curve: res.curve.map(function (p) { return { t: p[0], e: p[1] }; })
  };
}

/* ------------------------------------------------------------------------- */
/* Cross-sectional momentum across coins (spot, 1x, equal weight)             */
/* ------------------------------------------------------------------------- */

/* Aggregate 15m bars into complete UTC daily bars. A day is kept only when all
 * 96 15m bars are present; partial first/last days and holes are dropped, never
 * filled. Timestamp t is the UTC day start (00:00), and the bar closes at
 * t + 86400. */
function aggregateXsecDaily(bars15) {
  const byDay = new Map();
  for (const b of bars15) {
    if (!isFinite(b.t) || !isFinite(b.o) || !isFinite(b.h) || !isFinite(b.l) || !isFinite(b.c)) { continue; }
    const day = Math.floor(b.t / XSEC_DAY_SEC) * XSEC_DAY_SEC;
    let d = byDay.get(day);
    if (!d) {
      d = { t: day, o: b.o, h: b.h, l: b.l, c: b.c, v: Number(b.v || 0), n: 0 };
      byDay.set(day, d);
    }
    if (b.h > d.h) { d.h = b.h; }
    if (b.l < d.l) { d.l = b.l; }
    d.c = b.c;
    d.v += Number(b.v || 0);
    d.n++;
  }
  const out = [];
  for (const d of Array.from(byDay.values())) {
    if (d.n === XSEC_REQUIRED_BARS) { delete d.n; out.push(d); }
  }
  out.sort(function (a, b) { return a.t - b.t; });
  return out;
}

function loadXsecDataset() {
  const coins = XSEC_COINS.map(function (spec) {
    return { key: spec.key, label: spec.key, bars: aggregateXsecDaily(loadCsv(spec.file)) };
  });
  // Market filters: SPY daily from SPY_1440.csv and BTC daily from the existing
  // BTCUSD_1440.csv (full history; the BTC 15m file has only 12 months).
  const spy = loadCsv('SPY_1440.csv');
  const btc = loadCsv('BTCUSD_1440.csv');
  return { coins: coins, spy: spy, btc: btc };
}

/* True when the daily filter close is above its 200-day average, using only
 * filter bars timestamped strictly before the UTC day start of the decision. */
function xsecFilterPass(series, dayStart, period) {
  const need = period || XSEC_FILTER_DAYS;
  if (!series || series.length < need) { return false; }
  let lo = 0, hi = series.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (series[mid].t < dayStart) { lo = mid + 1; } else { hi = mid; }
  }
  const idx = lo - 1;
  if (idx + 1 < need) { return false; }
  let sum = 0.0;
  for (let k = idx - need + 1; k <= idx; k++) { sum += series[k].c; }
  return series[idx].c > sum / need;
}

/* Cross-sectional momentum portfolio. Spot-style longs; short variants are a
 * synthetic short overlay at 1x. No funding is charged (the funding files only
 * cover BTC/ETH/XRP, not this 10-coin basket). Equal weight across the held
 * coins, gross exposure capped at 1x (leverage_max 2x is never exceeded).
 *
 * Signal at UTC day D open uses only daily closes through D-1 (ranking and
 * market filter). Execution is at D's 15m-aggregated daily open (the first
 * 15m open of the UTC day) with the taker fee + 0.05% slippage per fill. */
function simulateXsec(params, dataset, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const lookback = Number(p.lookback_days);
  const holdCount = Number(p.hold_count);
  const rebalance = p.rebalance;
  const bearMode = p.bear_mode;
  const filter = p.market_filter;
  const startingBalance = opts.startingBalance === undefined ? STARTING_BALANCE : Number(opts.startingBalance);
  const leverage = opts.leverage === undefined ? 1.0 : Number(opts.leverage);
  const leverageMax = opts.leverageMax === undefined ? 2.0 : Number(opts.leverageMax);
  if (!(leverage >= 1.0 && leverage <= leverageMax && leverageMax <= 2.0)) {
    throw new Error('cross-sectional leverage must be 1x to 2x (got ' + leverage + ', max ' + leverageMax + ')');
  }
  if (['daily', 'weekly'].indexOf(rebalance) < 0) { throw new Error('unknown rebalance ' + JSON.stringify(rebalance)); }
  if (['flat', 'short'].indexOf(bearMode) < 0) { throw new Error('unknown bear_mode ' + JSON.stringify(bearMode)); }
  if (['off', 'spy_200', 'btc_200'].indexOf(filter) < 0) { throw new Error('unknown market_filter ' + JSON.stringify(filter)); }
  const takerFee = opts.takerFee === undefined ? TAKER_FEE : Number(opts.takerFee);
  const makerFee = opts.makerFee === undefined ? MAKER_FEE : Number(opts.makerFee);
  const slippage = opts.slippage === undefined ? SLIPPAGE : Number(opts.slippage);
  const feeRate = opts.feeMode === 'maker' ? makerFee : takerFee;

  const coins = dataset.coins.map(function (c) {
    const bars = c.bars.slice().sort(function (a, b) { return a.t - b.t; });
    const index = {};
    for (let i = 0; i < bars.length; i++) { index[bars[i].t] = i; }
    return { key: c.key, bars: bars, index: index };
  });
  const coinMap = {};
  for (const c of coins) { coinMap[c.key] = c; }
  const spy = dataset.spy || [];
  const btc = dataset.btc || [];

  const daySet = new Set();
  for (const c of coins) {
    for (const b of c.bars) {
      if (b.t >= startTs && b.t < endTs) { daySet.add(b.t); }
    }
  }
  const days = Array.from(daySet).sort(function (a, b) { return a - b; });

  let cash = startingBalance;
  const positions = new Map(); // key -> {qty (signed), side, entry_t}
  const trades = [];
  const curve = [];
  let peak = startingBalance, maxDd = 0.0;
  let totalDays = 0, heldDays = 0, longDays = 0, shortDays = 0, flatDays = 0, rebalanceDays = 0;

  function barAt(coin, t) {
    const i = coin.index[t];
    return i === undefined ? null : coin.bars[i];
  }
  function lastBarBefore(coin, t) {
    let lo = 0, hi = coin.bars.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (coin.bars[mid].t < t) { lo = mid + 1; } else { hi = mid; }
    }
    return lo > 0 ? coin.bars[lo - 1] : null;
  }
  function priceForOpen(key, t) {
    const coin = coinMap[key];
    const b = barAt(coin, t);
    if (b) { return b.o; }
    const prev = lastBarBefore(coin, t);
    return prev ? prev.c : null;
  }
  function priceForClose(key, t) {
    const coin = coinMap[key];
    const b = barAt(coin, t);
    if (b) { return b.c; }
    const prev = lastBarBefore(coin, t);
    return prev ? prev.c : null;
  }
  function equityAt(t, field) {
    let eq = cash;
    for (const [key, pos] of positions.entries()) {
      const price = field === 'open' ? priceForOpen(key, t) : priceForClose(key, t);
      if (price !== null) { eq += pos.qty * price; }
    }
    return eq;
  }
  function mark(price, qty, feeAmount) {
    // qty is signed: positive buys, negative sells.
    const fill = qty > 0 ? price * (1.0 + slippage) : price * (1.0 - slippage);
    const notional = Math.abs(qty) * fill;
    const fee = notional * feeRate;
    cash -= qty * fill + fee;
    return { fill: fill, fee: fee, notional: notional };
  }

  for (const day of days) {
    totalDays++;
    const isRebalanceDay = rebalance === 'daily' || new Date(day * 1000).getUTCDay() === 1;
    if (isRebalanceDay) {
      rebalanceDays++;
      const ranked = [];
      for (const c of coins) {
        const today = barAt(c, day);
        const prev = barAt(c, day - XSEC_DAY_SEC);
        if (!today || !prev) { continue; }
        const idx = c.index[day - XSEC_DAY_SEC];
        if (idx === undefined || idx < lookback) { continue; }
        const ret = prev.c / c.bars[idx - lookback].c - 1.0;
        ranked.push({ key: c.key, ret: ret });
      }
      ranked.sort(function (a, b) {
        if (b.ret !== a.ret) { return b.ret - a.ret; }
        return a.key < b.key ? -1 : 1;
      });
      let passed = true;
      if (filter === 'spy_200') { passed = xsecFilterPass(spy, day, XSEC_FILTER_DAYS); }
      else if (filter === 'btc_200') { passed = xsecFilterPass(btc, day, XSEC_FILTER_DAYS); }
      const targets = new Map();
      if (ranked.length >= holdCount) {
        if (passed) {
          for (let i = 0; i < holdCount; i++) { targets.set(ranked[i].key, 1); }
        } else if (bearMode === 'short') {
          for (let i = 0; i < holdCount; i++) { targets.set(ranked[ranked.length - 1 - i].key, -1); }
        }
      }
      const eqOpen = equityAt(day, 'open');
      const keys = new Set();
      for (const key of positions.keys()) { keys.add(key); }
      for (const key of targets.keys()) { keys.add(key); }
      for (const key of keys) {
        const openBar = barAt(coinMap[key], day);
        if (!openBar) { continue; }
        const current = positions.get(key);
        const curQty = current ? current.qty : 0.0;
        const sign = targets.has(key) ? targets.get(key) : 0;
        const targetNotional = sign === 0 ? 0.0 : sign * Math.abs(eqOpen) / holdCount;
        const rawQty = targetNotional / openBar.o;
        const desiredQty = rawQty >= 0 ? floorQty(rawQty) : -floorQty(-rawQty);
        const delta = desiredQty - curQty;
        if (Math.abs(delta) > 1e-12) {
          const fillInfo = mark(openBar.o, delta, feeRate);
          trades.push({
            pair: key, day: day, side: delta > 0 ? 'buy' : 'sell',
            fill: fillInfo.fill, qty: Math.abs(delta), notional: fillInfo.notional,
            fee: fillInfo.fee, reason: 'rebalance', target: sign > 0 ? 'long' : (sign < 0 ? 'short' : 'flat')
          });
        }
        const nextQty = curQty + (Math.abs(delta) > 1e-12 ? delta : 0);
        if (Math.abs(nextQty) < 1e-12) {
          positions.delete(key);
        } else if (positions.has(key) || Math.abs(delta) > 1e-12) {
          positions.set(key, { qty: nextQty, side: nextQty > 0 ? 'long' : 'short', entry_t: day });
        }
      }
      if (targets.size === 0) { flatDays++; }
      else if (targets.values().next().value > 0) { longDays++; }
      else { shortDays++; }
    }
    if (positions.size > 0) { heldDays++; }
    const eq = equityAt(day, 'close');
    if (eq > peak) { peak = eq; }
    const dd = peak > 0 ? (peak - eq) / peak * 100.0 : 0.0;
    if (dd > maxDd) { maxDd = dd; }
    if (opts.track) { curve.push({ t: day, e: eq }); }
  }

  // Liquidate all positions at the last close inside this block (no peeking).
  if (days.length && positions.size) {
    const lastDay = days[days.length - 1];
    for (const key of Array.from(positions.keys())) {
      const pos = positions.get(key);
      const px = priceForClose(key, lastDay);
      if (px === null) { continue; }
      const fillInfo = mark(px, -pos.qty, feeRate);
      trades.push({
        pair: key, day: lastDay, side: -pos.qty > 0 ? 'buy' : 'sell',
        fill: fillInfo.fill, qty: Math.abs(pos.qty), notional: fillInfo.notional,
        fee: fillInfo.fee, reason: 'end_of_block', target: 'flat'
      });
      positions.delete(key);
    }
  }
  if (opts.track && curve.length) { curve.push({ t: days[days.length - 1], e: cash }); }

  let feesTotal = 0;
  for (const tr of trades) { feesTotal += tr.fee; }
  return {
    pair: 'XSEC basket', leverage: leverage, leverage_max: leverageMax,
    entry_mode: opts.feeMode === 'maker' ? 'maker' : 'taker',
    trades: trades.length, wins: 0, losses: 0, win_rate_pct: null,
    avg_win: 0.0, avg_loss: 0.0,
    return_pct: (cash / startingBalance - 1.0) * 100.0, final_equity: cash,
    max_drawdown_pct: maxDd, fees_paid: feesTotal, funding_paid: 0.0,
    profit_factor: null, exposure_pct: totalDays ? heldDays / totalDays * 100.0 : 0.0,
    long_days: longDays, short_days: shortDays, flat_days: flatDays, rebalance_days: rebalanceDays,
    days: totalDays, exit_kinds: { rebalance: trades.filter(function (t) { return t.reason === 'rebalance'; }).length },
    exit_mode: 'rebalance', entry_rule: 'cross_sectional_momentum',
    risk_mode: 'equal_weight', risk_value: null,
    trade_log: opts.track ? trades.slice() : undefined,
    equity_curve: opts.track ? curve : undefined
  };
}

/* Buy-and-hold baselines for the cross-sectional report on the same block:
 * BTC alone (existing BTCUSD_1440.csv daily history) and an equal-weight
 * basket of the coins that have a bar on the first block day. */
function xsecBaselines(dataset, startTs, endTs) {
  const coinRows = [];
  let firstDay = null;
  for (const c of dataset.coins) {
    const bars = c.bars.filter(function (b) { return b.t >= startTs && b.t < endTs; });
    if (!bars.length) { continue; }
    if (firstDay === null || bars[0].t < firstDay) { firstDay = bars[0].t; }
    const last = bars[bars.length - 1];
    const first = bars[0];
    coinRows.push({ key: c.key, first_t: first.t, first_close: first.c, last_close: last.c,
      return_pct: first.c > 0 ? (last.c / first.c - 1.0) * 100.0 : 0.0 });
  }
  const basketRows = coinRows.filter(function (r) { return r.first_t === firstDay; });
  const basket = basketRows.length
    ? basketRows.reduce(function (s, r) { return s + r.return_pct; }, 0.0) / basketRows.length : 0.0;
  const btcBars = dataset.btc.filter(function (b) { return b.t >= startTs && b.t < endTs; });
  const btcReturn = btcBars.length && btcBars[0].c > 0
    ? (btcBars[btcBars.length - 1].c / btcBars[0].c - 1.0) * 100.0 : 0.0;
  return {
    btc: btcReturn, btc_symbol: 'BTC/USD (BTCUSD_1440.csv)',
    basket: basket, basket_symbols: basketRows.map(function (r) { return r.key; }),
    basket_first_day_utc: firstDay === null ? null : new Date(firstDay * 1000).toISOString().replace('.000Z', 'Z'),
    coins: coinRows
  };
}

/* ------------------------------------------------------------------------- */
/* Funding carry and open-interest regime (three coins, daily, perps signals) */
/* ------------------------------------------------------------------------- */

function loadDerivPriceBars(file) {
  const doc = JSON.parse(fs.readFileSync(path.join(PAGE_DIR, file), 'utf8'));
  return BT.decodeSeries(doc).bars;
}

function loadFundingCsv(tag) {
  const text = fs.readFileSync(path.join(DATA_DIR, 'derivatives', tag + '_funding_8h.csv'), 'utf8');
  const lines = text.split(/\r?\n/);
  const out = [];
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i];
    if (!line) { continue; }
    const c = line.split(',');
    const t = Number(c[0]), hours = Number(c[1]), rate = Number(c[2]);
    if (isFinite(t) && isFinite(rate)) { out.push({ t: t, interval_hours: hours, rate: rate }); }
  }
  out.sort(function (a, b) { return a.t - b.t; });
  return out;
}

function loadOiCsv(tag) {
  const text = fs.readFileSync(path.join(DATA_DIR, 'derivatives', tag + '_open_interest_daily.csv'), 'utf8');
  const lines = text.split(/\r?\n/);
  const out = [];
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i];
    if (!line) { continue; }
    const c = line.split(',');
    const t = Number(c[0]), contracts = Number(c[1]), usdt = Number(c[2]);
    if (isFinite(t) && isFinite(usdt)) { out.push({ t: t, contracts: contracts, usdt: usdt }); }
  }
  out.sort(function (a, b) { return a.t - b.t; });
  return out;
}

function loadCarryDataset() {
  return DERIV_SERIES.map(function (spec) {
    return {
      key: spec.key, label: spec.key,
      bars: loadDerivPriceBars(spec.file), funding: loadFundingCsv(spec.tag)
    };
  });
}

function loadOiDataset() {
  return DERIV_SERIES.map(function (spec) {
    return {
      key: spec.key, label: spec.key,
      bars: loadDerivPriceBars(spec.file), funding: loadFundingCsv(spec.tag),
      oi: loadOiCsv(spec.tag)
    };
  });
}

/* Average of the last lookbackDays*3 8h funding observations known at closeT
 * (all funding timestamps <= closeT). Returns null when history is short. */
function carryAvgFunding(funding, closeT, lookbackDays) {
  const n = lookbackDays * 3;
  let lo = 0, hi = funding.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (funding[mid].t <= closeT) { lo = mid + 1; } else { hi = mid; }
  }
  const end = lo - 1;
  if (end + 1 < n) { return null; }
  let sum = 0.0;
  for (let k = end - n + 1; k <= end; k++) { sum += funding[k].rate; }
  return sum / n;
}

/* One funded 1x position account: full equity, taker fee + slippage per fill,
 * no leverage and no stop. Actual funding is charged only in funding_mode
 * 'perp': at every 8h event while held, cost = side_sign * qty * markPrice *
 * rate (long pays a positive rate, short receives it; negative rate reverses).
 * The mark price for a day's events is the prior daily close (known before the
 * events). Spot mode charges no funding. */
function makeDerivAccount(coin, fundingMode, opts) {
  const startingBalance = opts.startingBalance === undefined ? STARTING_BALANCE : Number(opts.startingBalance);
  const takerFee = opts.takerFee === undefined ? TAKER_FEE : Number(opts.takerFee);
  const slippage = opts.slippage === undefined ? SLIPPAGE : Number(opts.slippage);
  const feeRate = takerFee;
  const funding = (coin.funding || []).slice().sort(function (a, b) { return a.t - b.t; });
  let cash = startingBalance;
  let pos = null;
  const trades = [];
  const curve = [];
  let peak = startingBalance, maxDd = 0.0, totalBars = 0, heldBars = 0;

  function firstFundingAfter(t) {
    let lo = 0, hi = funding.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (funding[mid].t <= t) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }
  function accrue(closeT, lastClose) {
    if (!pos || fundingMode !== 'perp' || lastClose === null) { return; }
    let cost = 0.0;
    while (pos.funding_idx < funding.length && funding[pos.funding_idx].t <= closeT) {
      const ev = funding[pos.funding_idx];
      cost += pos.sign * pos.qty * lastClose * ev.rate;
      pos.funding_idx++;
    }
    if (cost !== 0.0) { cash -= cost; pos.funding += cost; }
  }
  function equity(price) {
    if (!pos) { return cash; }
    return cash + pos.sign * pos.qty * price;
  }
  function open(side, price, closeT) {
    const fill = side === 'long' ? price * (1.0 + slippage) : price * (1.0 - slippage);
    const qty = floorQty(cash / (price * (1.0 + feeRate)));
    if (qty <= 0) { return false; }
    const delta = side === 'long' ? qty : -qty;
    const fee = qty * fill * feeRate;
    cash -= delta * fill + fee;
    pos = {
      side: side, sign: side === 'long' ? 1.0 : -1.0, qty: qty,
      entry_price: fill, entry_t: closeT, entry_fee: fee, bars: 0,
      funding: 0.0, funding_idx: firstFundingAfter(closeT)
    };
    return true;
  }
  function close(price, closeT, kind) {
    const fill = pos.side === 'long' ? price * (1.0 - slippage) : price * (1.0 + slippage);
    const delta = pos.side === 'long' ? -pos.qty : pos.qty;
    const fee = pos.qty * fill * feeRate;
    cash -= delta * fill + fee;
    const pnl = pos.sign * pos.qty * (fill - pos.entry_price) - pos.entry_fee - fee - pos.funding;
    trades.push({
      pair: coin.key, side: pos.side, entry_t: pos.entry_t, exit_t: closeT,
      entry_price: pos.entry_price, exit_price: fill, qty: pos.qty, pnl: pnl,
      fees: pos.entry_fee + fee, funding: pos.funding, exit_kind: kind, bars: pos.bars
    });
    pos = null;
  }
  function liquidateIfNeeded(bar, closeT) {
    if (!pos) { return false; }
    // 1x short: liquidation at about 2x the entry fill (100% loss); a long
    // cannot lose more than its 1x notional. Daily high/low covers the intrabar level.
    if (pos.sign < 0 && bar.h >= pos.entry_price * 2.0) {
      close(pos.entry_price * 2.0, closeT, 'liquidation');
      if (cash < 0) { cash = 0; } // liquidation cannot take more than the 1x stake
      return true;
    }
    if (pos.sign > 0 && bar.l <= 0) { close(0.0, closeT, 'liquidation'); if (cash < 0) { cash = 0; } return true; }
    return false;
  }
  function mark(price, closeT, inBlock) {
    if (!inBlock) { return; }
    totalBars++;
    if (pos) { heldBars++; }
    const eq = equity(price);
    if (eq > peak) { peak = eq; }
    const dd = peak > 0 ? (peak - eq) / peak * 100.0 : 0.0;
    if (dd > maxDd) { maxDd = dd; }
    if (opts.track) { curve.push({ t: closeT, e: eq }); }
  }
  function finish(coinKey, leverage, ruleName) {
    let wins = 0, losses = 0, gp = 0, gl = 0, feesTotal = 0, fundingTotal = 0;
    const exitKinds = {};
    for (const t of trades) {
      if (t.pnl > 0) { wins++; gp += t.pnl; } else { losses++; gl += -t.pnl; }
      feesTotal += t.fees; fundingTotal += t.funding;
      exitKinds[t.exit_kind] = (exitKinds[t.exit_kind] || 0) + 1;
    }
    return {
      pair: coinKey, leverage: leverage || 1.0, entry_mode: 'taker',
      trades: trades.length, wins: wins, losses: losses,
      win_rate_pct: trades.length ? wins / trades.length * 100.0 : null,
      avg_win: wins ? gp / wins : 0.0, avg_loss: losses ? gl / losses : 0.0,
      return_pct: (cash / startingBalance - 1.0) * 100.0, final_equity: cash,
      max_drawdown_pct: maxDd, fees_paid: feesTotal, funding_paid: fundingTotal,
      profit_factor: gl > 0 ? gp / gl : null,
      exposure_pct: totalBars ? heldBars / totalBars * 100.0 : 0.0,
      exit_kinds: exitKinds, exit_mode: 'signal', entry_rule: ruleName,
      leverage_max: 1.0, risk_mode: 'equal_weight', risk_value: null,
      funding_mode: fundingMode, bars: totalBars,
      trade_log: opts.track ? trades.slice() : undefined,
      equity_curve: opts.track ? curve : undefined
    };
  }
  return { open: open, close: close, accrue: accrue, mark: mark, equity: equity, finish: finish, liquidateIfNeeded: liquidateIfNeeded,
           hasPos: function () { return pos !== null; }, pos: function () { return pos; } };
}

function simulateCarry(params, coin, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const threshold = Number(p.entry_threshold);
  const lookbackDays = Number(p.lookback_days);
  const hold = String(p.hold);
  const fundingMode = p.funding_mode === 'perp' ? 'perp' : 'spot';
  if (!(threshold > 0) || !(lookbackDays > 0)) { throw new Error('bad carry settings'); }
  if (hold !== 'until_flip' && !Object.prototype.hasOwnProperty.call(CARRY_HOLD_DAYS, hold)) {
    throw new Error('unknown carry hold ' + JSON.stringify(hold));
  }
  const acc = makeDerivAccount(coin, fundingMode, opts);
  const bars = coin.bars.slice().sort(function (a, b) { return a.t - b.t; });
  const funding = coin.funding || [];
  let lastClose = null, lastT = null;
  for (const bar of bars) {
    const closeT = bar.t + 86400;
    if (closeT > endTs) { break; }
    if (closeT <= startTs) { lastClose = bar.c; continue; }
    const pos = acc.pos();
    if (pos) { acc.accrue(closeT, lastClose); }
    const avg = carryAvgFunding(funding, closeT, lookbackDays);
    let exited = acc.liquidateIfNeeded(bar, closeT);
    if (acc.pos() && !exited) {
      const p = acc.pos();
      p.bars++;
      let shouldExit = false, reason = '';
      if (hold === 'until_flip') {
        if (p.side === 'long' && avg !== null && avg >= 0) { shouldExit = true; reason = 'funding_flip'; }
        if (p.side === 'short' && avg !== null && avg <= 0) { shouldExit = true; reason = 'funding_flip'; }
      } else if (p.bars >= CARRY_HOLD_DAYS[hold]) { shouldExit = true; reason = 'fixed_hold'; }
      if (shouldExit) { acc.close(bar.c, closeT, reason); exited = true; }
    }
    if (!acc.hasPos() && !exited && avg !== null) {
      if (avg > threshold) { acc.open('short', bar.c, closeT); }
      else if (avg < -threshold) { acc.open('long', bar.c, closeT); }
    }
    acc.mark(bar.c, closeT, true);
    lastClose = bar.c; lastT = closeT;
  }
  if (acc.hasPos()) { acc.close(lastClose, lastT, 'end_of_data'); }
  const res = acc.finish(coin.key, opts.leverage === undefined ? 1.0 : opts.leverage, 'funding_carry');
  return res;
}

function simulateOi(params, coin, startTs, endTs, opts) {
  opts = opts || {};
  const p = params || {};
  const lookback = Number(p.oi_lookback);
  const quadrant = p.quadrant;
  const mode = p.mode;
  const fundingMode = p.funding_mode === 'perp' ? 'perp' : 'spot';
  if ([1, 3, 7].indexOf(lookback) < 0) { throw new Error('bad oi_lookback'); }
  if (['new_longs', 'new_shorts', 'short_covering', 'long_liquidation'].indexOf(quadrant) < 0) { throw new Error('bad quadrant'); }
  if (['gate', 'standalone'].indexOf(mode) < 0) { throw new Error('bad oi mode'); }
  const acc = makeDerivAccount(coin, fundingMode, opts);
  const bars = coin.bars.slice().sort(function (a, b) { return a.t - b.t; });
  const byT = {};
  for (let i = 0; i < bars.length; i++) { byT[bars[i].t] = bars[i]; }
  const oiMap = {};
  for (const r of (coin.oi || [])) { oiMap[r.t] = r; }
  const closes = bars.map(function (b) { return b.c; });
  const bullish = quadrant === 'new_longs' || quadrant === 'short_covering';
  let lastClose = null, lastT = null, sum100 = 0.0;
  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    const closeT = bar.t + 86400;
    if (closeT > endTs) { break; }
    sum100 += bar.c;
    if (i >= 100) { sum100 -= closes[i - 100]; }
    const sma100 = i >= 99 ? sum100 / 100.0 : null;
    let priorHigh = -Infinity;
    if (i >= 20) {
      for (let k = i - 20; k < i; k++) { if (bars[k].h > priorHigh) { priorHigh = bars[k].h; } }
    }
    const trendEntry = sma100 !== null && i >= 20 && bar.c > sma100 && bar.c > priorHigh;
    const trendExit = sma100 !== null && bar.c < sma100;
    const prevBar = byT[bar.t - lookback * 86400];
    const oiNow = oiMap[bar.t];
    const oiPrev = oiMap[bar.t - lookback * 86400];
    let quadMatch = false;
    if (prevBar && oiNow && oiPrev) {
      const oiUp = oiNow.usdt > oiPrev.usdt;
      const priceUp = bar.c > prevBar.c;
      if (quadrant === 'new_longs') { quadMatch = oiUp && priceUp; }
      else if (quadrant === 'new_shorts') { quadMatch = oiUp && !priceUp; }
      else if (quadrant === 'short_covering') { quadMatch = !oiUp && priceUp; }
      else { quadMatch = !oiUp && !priceUp; }
    }
    if (closeT <= startTs) { lastClose = bar.c; continue; }
    const pos = acc.pos();
    if (pos) { acc.accrue(closeT, lastClose); }
    let exited = acc.liquidateIfNeeded(bar, closeT);
    if (acc.pos() && !exited) {
      const p = acc.pos();
      p.bars++;
      const shouldExit = mode === 'gate' ? trendExit : !quadMatch;
      if (shouldExit) { acc.close(bar.c, closeT, mode === 'gate' ? 'trend_exit' : 'quadrant_exit'); exited = true; }
    }
    if (!acc.hasPos() && !exited) {
      if (mode === 'gate') {
        if (trendEntry && quadMatch) { acc.open('long', bar.c, closeT); }
      } else if (quadMatch) {
        acc.open(bullish ? 'long' : 'short', bar.c, closeT);
      }
    }
    acc.mark(bar.c, closeT, true);
    lastClose = bar.c; lastT = closeT;
  }
  if (acc.hasPos()) { acc.close(lastClose, lastT, 'end_of_data'); }
  return acc.finish(coin.key, opts.leverage === undefined ? 1.0 : opts.leverage, 'oi_regime');
}

/* ------------------------------------------------------------------------- */
/* Data loading (cached candles)                                              */
/* ------------------------------------------------------------------------- */

function loadCsv(name) {
  const text = fs.readFileSync(path.join(DATA_DIR, name), 'utf8');
  const lines = text.split(/\r?\n/);
  const out = [];
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i];
    if (!line) { continue; }
    const c = line.split(',');
    const bar = { t: Number(c[0]), o: Number(c[1]), h: Number(c[2]), l: Number(c[3]), c: Number(c[4]) };
    if (c.length > 6 && c[6] !== '') { bar.spread_pips = Number(c[6]); }
    out.push(bar);
  }
  out.sort(function (a, b) { return a.t - b.t; });
  return out;
}

function loadDayDataset() {
  const ds = {};
  for (const spec of DAY_PAIRS) {
    ds[spec.pair] = {
      bars15: loadCsv(spec.key + '_15.csv'),
      bars4: loadCsv(spec.key + '_240.csv')
    };
  }
  return ds;
}

function loadOrbDataset() {
  return ORB_SERIES.map(function (spec) {
    return {
      key: spec.key, label: spec.pair, pair: spec.pair,
      spread_pips: spec.spread_pips, bars: loadCsv(spec.key + '_15.csv')
    };
  });
}

function loadTrendDataset(market, timeframe) {
  const byTf = TREND_SERIES[market];
  if (!byTf) { throw new Error('unknown market "' + market + '" for the trend rule (use crypto, stock or forex)'); }
  const tf = timeframe || '4h';
  const specs = byTf[tf];
  if (!specs) {
    throw new Error('no ' + tf + ' candles for market "' + market + '" (available: ' + Object.keys(byTf).join(', ') + ')');
  }
  return specs.map(function (spec) {
    const doc = JSON.parse(fs.readFileSync(path.join(PAGE_DIR, spec.file), 'utf8'));
    const s = BT.decodeSeries(doc);
    return { key: spec.pair, label: spec.pair, bars: s.bars };
  });
}

/* Buy and hold of a block (no fees, no leverage): first close to last close.
 * Day: 15m closes in (start, end]. Trend: bars stamped in [start, end]. */
function holdReturns(rule, data, start, end) {
  const out = {};
  if (rule === 'carry' || rule === 'oi') {
    for (const c of data) {
      let first = null, last = null;
      for (const b of c.bars) {
        const closeT = b.t + 86400;
        if (closeT > start && closeT <= end) {
          if (first === null) { first = b.c; }
          last = b.c;
        }
      }
      out[c.key] = first && last ? (last / first - 1.0) * 100.0 : 0.0;
    }
  } else if (rule === 'xsec') {
    for (const c of data.coins) {
      let first = null, last = null;
      for (const b of c.bars) {
        if (b.t >= start && b.t < end) {
          if (first === null) { first = b.c; }
          last = b.c;
        }
      }
      out[c.key] = first && last ? (last / first - 1.0) * 100.0 : 0.0;
    }
  } else if (rule === 'day') {
    for (const pair of Object.keys(data)) {
      let first = null, last = null;
      for (const b of data[pair].bars15) {
        const closeT = b.t + DAY_MS;
        if (closeT > start && closeT <= end) {
          if (first === null) { first = b.c; }
          last = b.c;
        }
      }
      out[pair] = first && last ? (last / first - 1.0) * 100.0 : 0.0;
    }
  } else {
    for (const s of data) {
      let first = null, last = null;
      for (const b of s.bars) {
        if (b.t >= start && b.t <= end) {
          if (first === null) { first = b.c; }
          last = b.c;
        }
      }
      out[s.key] = first && last ? (last / first - 1.0) * 100.0 : 0.0;
    }
  }
  return out;
}

module.exports = {
  TAKER_FEE, MAKER_FEE, SLIPPAGE, FUNDING_RATE_ANNUAL, LIQ_GAP, LIQ_STOP_FRACTION, MAKER_FILL_CANDLES,
  STARTING_BALANCE, QTY_DECIMALS, DAY_MS, H4_MS, DAY_PAIRS, ORB_SERIES, TREND_SERIES, XSEC_COINS, XSEC_DAY_SEC, XSEC_FILTER_DAYS, DERIV_SERIES, BT,
  DAY_CONFIRM_ENTRY_BARS, DAY_FRESH_BREAKOUT_4H, DAY_FRESH_WINDOW_15M,
  floorQty, liquidationPrice, riskAmountFor, calcTrade,
  dayFilterSide, dayAtr, dayTrigger, dayStopFor, dayStopForSignal, dayFreshBreakoutSide, h4Index,
  simulateDay, simulateTrend, trendArrays, simulateRegime, simulateOrb, simulateXsec,
  aggregateXsecDaily, loadXsecDataset, xsecFilterPass, xsecBaselines,
  loadCarryDataset, loadOiDataset, carryAvgFunding, simulateCarry, simulateOi,
  loadDayDataset, loadOrbDataset, loadTrendDataset, holdReturns
};
