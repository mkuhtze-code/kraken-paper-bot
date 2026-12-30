/* Worker thread for the research loop: scores variants on cached candles.
 *
 * One worker loads the data ONCE (the visible copy only: cut at the end of
 * the prove block, so sealed candles are never loaded during a search), then
 * scores variants sent by the pool. No browser, no page.
 */
'use strict';

const { parentPort, workerData } = require('worker_threads');
const core = require('./core.js');
const splits = require('./splits.js');
const bounds = require('./bounds.js');
const scoring = require('./scoring.js');

const cfg = workerData;
const rule = bounds.getRule(cfg.rule);
const fixed = Object.assign({}, rule.fixed, cfg.fixed || {});
const blocks = cfg.blocks; // {name: {start, end}}

let data;
if (cfg.rule === 'day') {
  data = core.loadDayDataset();
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleDay(data, cfg.cutoff); }
} else if (cfg.rule === 'orb') {
  data = core.loadOrbDataset();
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleOrb(data, cfg.cutoff); }
} else if (cfg.rule === 'xsec') {
  data = core.loadXsecDataset();
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleXsec(data, cfg.cutoff); }
} else if (cfg.rule === 'carry') {
  data = core.loadCarryDataset();
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleCarry(data, cfg.cutoff); }
} else if (cfg.rule === 'oi') {
  data = core.loadOiDataset();
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleOi(data, cfg.cutoff); }
} else {
  data = core.loadTrendDataset(cfg.market, cfg.timeframe || null);
  if (cfg.cutoff !== null && cfg.cutoff !== undefined) { data = splits.visibleTrend(data, cfg.cutoff); }
}

// Buy-and-hold of each block (the same for every variant).
const holds = {};
for (const name of Object.keys(blocks)) {
  holds[name] = core.holdReturns(cfg.rule, data, blocks[name].start, blocks[name].end);
}

function runBlock(settings, block, cache) {
  const coins = [];
  if (cfg.rule === 'day') {
    for (const pair of Object.keys(data)) {
      const d = data[pair];
      const res = core.simulateDay(settings, d.bars15, d.bars4, block.start, block.end, Object.assign({}, fixed, { pair: pair }));
      coins.push(res);
    }
  } else if (cfg.rule === 'orb') {
    for (const s of data) {
      const res = core.simulateOrb(settings, s, block.start, block.end, {});
      coins.push(res);
    }
  } else if (cfg.rule === 'regime') {
    for (const s of data) {
      const res = core.simulateRegime(settings, s.bars, block.start, block.end, { pair: s.key });
      coins.push(res);
    }
  } else if (cfg.rule === 'xsec') {
    const res = core.simulateXsec(settings, data, block.start, block.end, {
      startingBalance: rule.startingBalance, leverage: fixed.leverage, leverageMax: fixed.leverage_max,
      feeMode: fixed.fee_mode, cache: cache
    });
    coins.push(res);
  } else if (cfg.rule === 'carry') {
    for (const s of data) {
      const res = core.simulateCarry(settings, s, block.start, block.end, { startingBalance: rule.startingBalance, leverage: fixed.leverage });
      coins.push(res);
    }
  } else if (cfg.rule === 'oi') {
    for (const s of data) {
      const res = core.simulateOi(settings, s, block.start, block.end, { startingBalance: rule.startingBalance, leverage: fixed.leverage });
      coins.push(res);
    }
  } else {
    const res = core.simulateTrend(settings, data, block.start, block.end, {
      startingBalance: rule.startingBalance, leverage: fixed.leverage, leverageMax: fixed.leverage_max,
      riskPct: fixed.risk_value, cache: cache
    });
    coins.push(res);
  }
  return scoring.blockResult(coins);
}

function scoreVariant(settings) {
  // Reject settings outside the bounds instead of scoring them (no clipping).
  const clean = bounds.validateSettings(cfg.rule, settings);
  const out = {};
  const cache = {}; // per-variant signal arrays shared by the tune and prove runs
  for (const name of Object.keys(blocks)) { out[name] = runBlock(clean, blocks[name], cache); }
  return out;
}

parentPort.postMessage({ ready: true, holds: holds, bounds_ok: true });
parentPort.on('message', function (msg) {
  try {
    const result = scoreVariant(msg.params);
    parentPort.postMessage({ id: msg.id, result: result, holds: holds });
  } catch (err) {
    parentPort.postMessage({ id: msg.id, error: String(err && err.message ? err.message : err) });
  }
});
