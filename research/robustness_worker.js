/* Worker thread for the robustness attack: scores fixed settings on any
 * requested time blocks and can return weekly marks for the sealed win split.
 *
 * The robustness attack is allowed to read the full data set (including the
 * sealed block) because the winner settings are already fixed. It never
 * changes a live bot, a fee constant or a rule.
 */
'use strict';

const { parentPort, workerData } = require('worker_threads');
const core = require('./core.js');
const bounds = require('./bounds.js');
const scoring = require('./scoring.js');

const cfg = workerData;
const rule = bounds.getRule(cfg.rule);
const fixed = Object.assign({}, rule.fixed);
const WEEK_SEC = 7 * 86400;
const DAY_SEC = 86400;

let data;
if (cfg.rule === 'day') {
  data = core.loadDayDataset();
} else if (cfg.rule === 'orb') {
  data = core.loadOrbDataset();
} else if (cfg.rule === 'xsec') {
  data = core.loadXsecDataset();
} else if (cfg.rule === 'carry') {
  data = core.loadCarryDataset();
} else if (cfg.rule === 'oi') {
  data = core.loadOiDataset();
} else {
  data = core.loadTrendDataset(cfg.market, cfg.timeframe || null);
}

// Monday 00:00 UTC of the week that holds timestamp t (seconds).
function weekStartSec(t) {
  const day = Math.floor(t / DAY_SEC);
  const monday = day - ((((day - 4) % 7) + 7) % 7);
  return monday * DAY_SEC;
}

const holdsCache = new Map();
function holdsFor(blocks) {
  const out = {};
  for (const name of Object.keys(blocks)) {
    const b = blocks[name];
    const key = b.start + '|' + b.end;
    if (!holdsCache.has(key)) {
      holdsCache.set(key, core.holdReturns(cfg.rule, data, b.start, b.end));
    }
    out[name] = holdsCache.get(key);
  }
  return out;
}

function seriesBars(s) {
  if (cfg.rule === 'day') {
    const list = [];
    for (const pair of Object.keys(data)) {
      list.push({ key: pair, bars: data[pair].bars15 });
    }
    return list;
  }
  if (cfg.rule === 'xsec') { return data.coins; }
  return data;
}

const weeksCache = new Map();
function marketWeeksFor(block) {
  const key = block.start + '|' + block.end;
  if (weeksCache.has(key)) { return weeksCache.get(key); }
  const byWeek = new Map(); // week_start -> [returns]
  for (const s of seriesBars(data)) {
    const first = new Map();
    const last = new Map();
    for (const b of s.bars) {
      if (b.t < block.start || b.t > block.end) { continue; }
      const ws = weekStartSec(b.t);
      if (!first.has(ws)) { first.set(ws, b.c); }
      last.set(ws, b.c);
    }
    for (const [ws, f] of first.entries()) {
      const l = last.get(ws);
      if (f > 0) {
        if (!byWeek.has(ws)) { byWeek.set(ws, []); }
        byWeek.get(ws).push((l / f - 1) * 100);
      }
    }
  }
  const out = [];
  for (const ws of Array.from(byWeek.keys()).sort(function (a, b) { return a - b; })) {
    out.push({ week_start: ws, week_end: ws + WEEK_SEC, return_pct: scoring.round(scoring.median(byWeek.get(ws))) });
  }
  weeksCache.set(key, out);
  return out;
}

function runBlock(settings, block, cache, cost, track) {
  const coins = [];
  const extras = { trade_log: [], equity_curves: [] };
  const c = cost || {};
  const trackOpt = track ? { track: true } : {};
  if (cfg.rule === 'day') {
    for (const pair of Object.keys(data)) {
      const d = data[pair];
      const opts = Object.assign({}, fixed, { pair: pair }, c, trackOpt);
      const res = core.simulateDay(settings, d.bars15, d.bars4, block.start, block.end, opts);
      coins.push(res);
      if (track) {
        if (res.trade_log) {
          for (const t of res.trade_log) { extras.trade_log.push(Object.assign({ pair: pair }, t)); }
        }
      }
    }
  } else if (cfg.rule === 'orb') {
    for (const s of data) {
      const res = core.simulateOrb(settings, s, block.start, block.end, c || {});
      coins.push(res);
      if (track && res.equity_curve) { extras.equity_curves.push(res.equity_curve); }
      if (track && res.trade_log) {
        for (const t of res.trade_log) { extras.trade_log.push(Object.assign({ pair: res.pair }, t)); }
      }
    }
  } else if (cfg.rule === 'regime') {
    for (const s of data) {
      const opts = Object.assign({ pair: s.key }, c, trackOpt);
      const res = core.simulateRegime(settings, s.bars, block.start, block.end, opts);
      coins.push(res);
      if (track && res.equity_curve) { extras.equity_curves.push(res.equity_curve); }
      if (track && res.trade_log) {
        for (const t of res.trade_log) { extras.trade_log.push(Object.assign({ pair: s.key }, t)); }
      }
    }
  } else if (cfg.rule === 'xsec') {
    const opts = Object.assign({
      startingBalance: rule.startingBalance, leverage: fixed.leverage, leverageMax: fixed.leverage_max,
      feeMode: fixed.fee_mode, cache: cache
    }, c, trackOpt);
    const res = core.simulateXsec(settings, data, block.start, block.end, opts);
    coins.push(res);
    if (track && res.equity_curve) { extras.equity_curves.push(res.equity_curve); }
    if (track && res.trade_log) {
      for (const t of res.trade_log) { extras.trade_log.push(t); }
    }
  } else if (cfg.rule === 'carry' || cfg.rule === 'oi') {
    for (const s of data) {
      const opts = Object.assign({ startingBalance: rule.startingBalance, leverage: fixed.leverage }, c, trackOpt);
      const res = cfg.rule === 'carry'
        ? core.simulateCarry(settings, s, block.start, block.end, opts)
        : core.simulateOi(settings, s, block.start, block.end, opts);
      coins.push(res);
      if (track && res.equity_curve) { extras.equity_curves.push(res.equity_curve); }
      if (track && res.trade_log) {
        for (const t of res.trade_log) { extras.trade_log.push(Object.assign({ pair: s.key }, t)); }
      }
    }
  } else {
    const opts = Object.assign({
      startingBalance: rule.startingBalance, leverage: fixed.leverage, leverageMax: fixed.leverage_max,
      riskPct: fixed.risk_value, cache: cache
    }, c, trackOpt);
    const res = core.simulateTrend(settings, data, block.start, block.end, opts);
    coins.push(res);
    if (track && res.equity_curve) { extras.equity_curves.push(res.equity_curve); }
    if (track && res.trade_log) {
      for (const t of res.trade_log) { extras.trade_log.push(t); }
    }
  }
  let equityCurve = null;
  if (extras.equity_curves.length === 1) {
    equityCurve = extras.equity_curves[0];
  } else if (extras.equity_curves.length > 1) {
    // Sum the coins' equity at each timestamp (each coin starts with its own balance).
    const sum = new Map();
    for (const curve of extras.equity_curves) {
      for (const p of curve) { sum.set(p.t, (sum.get(p.t) || 0) + p.e); }
    }
    equityCurve = Array.from(sum.keys()).sort(function (a, b) { return a - b; }).map(function (t) {
      return { t: t, e: scoring.round(sum.get(t), 6) };
    });
  }
  return { result: scoring.blockResult(coins), extras: track ? { trade_log: extras.trade_log, equity_curve: equityCurve } : null };
}

function scoreJob(msg) {
  const clean = bounds.validateSettings(cfg.rule, msg.params);
  const out = { blocks: {}, holds: {}, tracks: {}, market_weeks: {} };
  const cache = {};
  for (const name of Object.keys(msg.blocks || {})) {
    const block = msg.blocks[name];
    const r = runBlock(clean, block, cache, msg.cost || null, !!msg.track);
    out.blocks[name] = r.result;
    if (msg.track) {
      out.tracks[name] = r.extras;
      out.market_weeks[name] = marketWeeksFor(block);
    }
  }
  out.holds = holdsFor(msg.blocks || {});
  return out;
}

parentPort.postMessage({ ready: true });
parentPort.on('message', function (msg) {
  try {
    parentPort.postMessage({ id: msg.id, result: scoreJob(msg) });
  } catch (err) {
    parentPort.postMessage({ id: msg.id, error: String(err && err.message ? err.message : err) });
  }
});
