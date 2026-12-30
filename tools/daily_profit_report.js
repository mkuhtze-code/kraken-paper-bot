#!/usr/bin/env node
/* Read-only report helper for docs/DAILY_PROFIT_FEASIBILITY.md.
 *
 * Part B: re-run the saved research settings at three fee levels with the
 * measured $10k p90 slippage from docs/EXECUTION_EDGE.md. Rules, risk and
 * leverage stay unchanged. The sealed block is never read.
 * Part C: daily activity and green-day stats for the median variant of each
 * research family / bot profile. No live bot or config is touched.
 *
 * Usage:
 *   node tools/daily_profit_report.js --part B [--family day]
 *   node tools/daily_profit_report.js --part C
 */
'use strict';

const fs = require('fs');
const path = require('path');
const core = require('../research/core.js');
const splits = require('../research/splits.js');

const ROOT = path.join(__dirname, '..');
const RES = path.join(ROOT, 'data', 'research');

const COST_LEVELS = [
  { label: '0.40/0.16', taker: 0.0040, maker: 0.0016 },
  { label: '0.10/0.05', taker: 0.0010, maker: 0.0005 },
  { label: '0.05/0.02', taker: 0.0005, maker: 0.0002 }
];

// docs/EXECUTION_EDGE.md table 2: $10k slippage p90, in bps, converted to a
// fraction. Coins with no measured line use the largest measured p90 (XRP,
// 1.55 bps) as a stated proxy, never a new guess.
const SLIP_BPS = {
  'BTC/USD': 0.30, 'ETH/USD': 0.75, 'XRP/USD': 1.55, 'SOL/USD': 1.32
};
const PROXY_BPS = 1.55;
function slipFor(pair) { return (SLIP_BPS[pair] === undefined ? PROXY_BPS : SLIP_BPS[pair]) / 10000; }
const TREND_SLIP = 1.55 / 10000; // one input for the 3-coin portfolio: largest measured p90
const ORB_SLIP = 0.0005;         // FX measured slippage is unknown; keep the existing value

function readJson(name) { return JSON.parse(fs.readFileSync(path.join(RES, name), 'utf8')); }
function median(a) {
  if (!a.length) return null;
  const s = a.slice().sort(function (x, y) { return x - y; });
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
function scoreCoins(coins) { return median(coins.map(function (c) { return c.return_pct; })); }

function familyRuns() {
  return [
    { id: 'day', rule: 'day', name: 'Day rule', file: 'day-crypto-20261229-1.json' },
    { id: 'trend4h', rule: 'trend', name: 'Trend 4h', file: 'trend-crypto-4h-20261229-1.json', market: 'crypto', timeframe: '4h' },
    { id: 'trend1d', rule: 'trend', name: 'Trend 1d', file: 'trend-crypto-1d-20261229-1.json', market: 'crypto', timeframe: '1d' },
    { id: 'orb', rule: 'orb', name: 'Forex ORB', file: null },
    { id: 'xsec', rule: 'xsec', name: 'Cross-sectional', file: 'xsec-crypto-20261230-1.json' },
    { id: 'carry', rule: 'carry', name: 'Funding carry', file: 'carry-crypto-20261230-1.json' },
    { id: 'oi', rule: 'oi', name: 'OI regime', file: 'oi-crypto-20261230-1.json' }
  ];
}

function orbSettings() {
  const out = [];
  for (const bc of [15, 60, 240]) {
    for (const sm of ['band', 'atr']) {
      for (const ex of ['day_close', 'target_1.5', 'target_2', 'target_3']) {
        out.push(Object.assign({}, core.BT.ORB_DEFAULT_PARAMS, {
          band_candle_minutes: bc, stop_mode: sm, exit_mode: ex
        }));
      }
    }
  }
  return out;
}

function runOrb() {
  const data = core.loadOrbDataset();
  const axis = splits.orbAxis(data);
  const sp = splits.makeSplits(axis.t0, axis.t1);
  const blocks = { tune: sp.tune, prove: sp.prove };
  const settings = orbSettings();
  const results = {};
  for (const name of ['tune', 'prove']) {
    const scores = [];
    for (const st of settings) {
      const coins = data.map(function (s) {
        return core.simulateOrb(st, s, blocks[name].start, blocks[name].end, { slippage: ORB_SLIP });
      });
      scores.push(scoreCoins(coins));
    }
    results[name] = scores;
  }
  // ORB has no taker/maker fee and FX slippage has no measured value, so the
  // three fee levels give the same result. Report the one run at each label.
  const levels = COST_LEVELS.map(function (lv) {
    return summarize(levelsScores(results, lv), settings.length);
  });
  return {
    id: 'orb', name: 'Forex ORB', rule: 'orb', n: settings.length,
    blocks: blockLabels(blocks), slippage: 'FX: 5 bps kept (measured FX slippage unknown); spread 0.8/1.2/1.0 pips',
    note: 'No taker/maker fee in this rule; all three fee levels give the same number.',
    levels: levels, turns_positive_at: null
  };
}
function levelsScores(base) { return base; }

function blockLabels(blocks) {
  return {
    tune: { start_utc: new Date(blocks.tune.start * 1000).toISOString().replace('.000Z', 'Z'), end_utc: new Date(blocks.tune.end * 1000).toISOString().replace('.000Z', 'Z') },
    prove: { start_utc: new Date(blocks.prove.start * 1000).toISOString().replace('.000Z', 'Z'), end_utc: new Date(blocks.prove.end * 1000).toISOString().replace('.000Z', 'Z') }
  };
}

function summarize(base, n) {
  const tune = base.tune, prove = base.prove;
  const both = tune.filter(function (v, i) { return v > 0 && prove[i] > 0; }).length;
  return {
    median_tune: median(tune), median_prove: median(prove),
    positive_tune: tune.filter(function (v) { return v > 0; }).length,
    positive_prove: prove.filter(function (v) { return v > 0; }).length,
    positive_both: both, n: n,
    share_positive_tune: tune.filter(function (v) { return v > 0; }).length / n,
    share_positive_prove: prove.filter(function (v) { return v > 0; }).length / n,
    share_positive_both: both / n
  };
}

function runFamily(fam) {
  if (fam.id === 'orb') return runOrb();
  const doc = readJson(fam.file);
  const variants = doc.variants;
  const blocks = { tune: doc.blocks.tune, prove: doc.blocks.prove };
  const fixed = doc.cost_model && doc.cost_model.risk ? doc.cost_model.risk : {};
  const base = { tune: [null, null, null], prove: [null, null, null] };
  base.tune = COST_LEVELS.map(function () { return []; });
  base.prove = COST_LEVELS.map(function () { return []; });
  let cacheData = null;
  if (fam.rule === 'trend') cacheData = core.loadTrendDataset(fam.market, fam.timeframe);
  if (fam.id === 'day') cacheData = core.loadDayDataset();
  if (fam.id === 'xsec') cacheData = core.loadXsecDataset();
  if (fam.id === 'carry') cacheData = core.loadCarryDataset();
  if (fam.id === 'oi') cacheData = core.loadOiDataset();

  for (let vi = 0; vi < variants.length; vi++) {
    const p = variants[vi].params;
    for (let li = 0; li < COST_LEVELS.length; li++) {
      const lv = COST_LEVELS[li];
      for (const name of ['tune', 'prove']) {
        const b = blocks[name];
        const s = [];
        if (fam.id === 'day') {
          for (const pair of Object.keys(cacheData)) {
            const d = cacheData[pair];
            s.push(core.simulateDay(p, d.bars15, d.bars4, b.start, b.end, {
              pair: pair, slippage: slipFor(pair), takerFee: lv.taker, makerFee: lv.maker,
              startingBalance: 10000, leverage: fixed.leverage, leverageMax: fixed.leverage_max,
              riskMode: fixed.risk_mode, riskValue: fixed.risk_value,
              confirmEntryBars: fixed.confirm_entry_bars, freshBreakout4h: fixed.fresh_breakout_4h,
              freshWindow15m: fixed.fresh_window_15m
            }));
          }
        } else if (fam.rule === 'trend') {
          const cache = vi >= 0 ? (base['cache_' + vi] = base['cache_' + vi] || {}) : {};
          s.push(core.simulateTrend(p, cacheData, b.start, b.end, {
            startingBalance: 10000, leverage: 1, leverageMax: 1, riskPct: fixed.risk_value,
            slippage: TREND_SLIP, takerFee: lv.taker, makerFee: lv.maker, cache: cache
          }));
        } else if (fam.id === 'xsec') {
          s.push(core.simulateXsec(p, cacheData, b.start, b.end, {
            startingBalance: 10000, leverage: 1, leverageMax: 2, feeMode: 'taker',
            slippage: TREND_SLIP, takerFee: lv.taker, makerFee: lv.maker
          }));
        } else if (fam.id === 'carry' || fam.id === 'oi') {
          for (const coin of cacheData) {
            const fn = fam.id === 'carry' ? core.simulateCarry : core.simulateOi;
            s.push(fn(p, coin, b.start, b.end, {
              startingBalance: 10000, leverage: 1, slippage: slipFor(coin.key),
              takerFee: lv.taker, makerFee: lv.maker
            }));
          }
        }
        base[name][li].push(scoreCoins(s));
      }
    }
    if (vi % 100 === 0) process.stderr.write(fam.id + ' ' + vi + '/' + variants.length + '\n');
    delete base['cache_' + vi];
  }
  const n = variants.length;
  const levels = COST_LEVELS.map(function (lv, li) {
    return summarize({ tune: base.tune[li], prove: base.prove[li] }, n);
  });
  // Find the first tested level with both block medians above zero.
  let turn = null;
  for (let li = 0; li < levels.length; li++) {
    if (levels[li].median_tune > 0 && levels[li].median_prove > 0) { turn = COST_LEVELS[li].label; break; }
  }
  return {
    id: fam.id, name: fam.name, rule: fam.rule, n: n,
    blocks: blockLabels(blocks),
    slippage: fam.rule === 'trend' || fam.id === 'xsec'
      ? 'crypto portfolio: 1.55 bps (largest measured $10k p90)'
      : 'per coin: BTC 0.30, ETH 0.75, XRP 1.55 bps ($10k p90); no measured coins use 1.55 bps proxy',
    levels: levels, turns_positive_at: turn
  };
}

function partB(only) {
  const out = [];
  const fams = familyRuns().filter(function (f) { return !only || f.id === only; });
  for (const fam of fams) out.push(runFamily(fam));
  return out;
}

/* ------------------------------------------------------------------------- */
/* Part C: daily activity for each bot profile                                */
/* ------------------------------------------------------------------------- */

function decodeFile(name) {
  return core.BT.decodeSeries(JSON.parse(fs.readFileSync(path.join(ROOT, 'docs', 'data', 'backtest', name), 'utf8')));
}
function dayKey(ts) { return Math.floor(ts / 86400) * 86400; }
function weekKey(ts) {
  const d = new Date(ts * 1000);
  const dow = (d.getUTCDay() + 6) % 7; // Monday = 0
  return dayKey(ts) - dow * 86400;
}
function monthKey(ts) { return new Date(ts * 1000).toISOString().slice(0, 7); }
function nextMonth(key) {
  const [y, m] = key.split('-').map(Number);
  return m === 12 ? (y + 1) + '-01' : y + '-' + String(m + 1).padStart(2, '0');
}

function dailyStats(trades, startTs, endTs, startingEquity) {
  const startDay = dayKey(startTs), endDay = dayKey(endTs);
  const nDays = Math.round((endDay - startDay) / 86400) + 1;
  const byDay = new Map();
  let wins = 0, losses = 0, gp = 0, gl = 0, fees = 0, notional = 0, tradesN = 0;
  for (const tr of trades) {
    const ts = tr.exit_t !== undefined ? tr.exit_t : tr.exit_time;
    if (ts === undefined || ts === null) continue;
    const k = dayKey(ts);
    if (k < startDay || k > endDay) continue;
    const cur = byDay.get(k) || { pnl: 0, trades: 0, fees: 0 };
    cur.pnl += tr.pnl || 0;
    cur.trades += 1;
    cur.fees += tr.fees || 0;
    byDay.set(k, cur);
    tradesN++;
    fees += tr.fees || 0;
    if (tr.notional) notional += tr.notional;
    else if (tr.qty && tr.entry_price) notional += tr.qty * tr.entry_price;
    if (tr.pnl > 0) { wins++; gp += tr.pnl; } else { losses++; gl += -tr.pnl; }
  }
  const days = [];
  for (let k = startDay; k <= endDay; k += 86400) days.push(k);
  let tradedDays = 0, greenDays = 0, largestLoss = 0, largestGreen = 0, runLoss = 0, runGreen = 0;
  let cum = 0, peak = 0, peakDay = startDay, maxDd = 0, maxDdDays = 0, maxDdPct = 0;
  const pnlByDay = new Map();
  for (const k of days) {
    const cur = byDay.get(k) || { pnl: 0, trades: 0, fees: 0 };
    pnlByDay.set(k, cur.pnl);
    if (cur.trades > 0) tradedDays++;
    if (cur.pnl > 0) { greenDays++; runGreen++; runLoss = 0; if (runGreen > largestGreen) largestGreen = runGreen; }
    else if (cur.pnl < 0) { runLoss++; runGreen = 0; if (runLoss > largestLoss) largestLoss = runLoss; }
    else { runLoss = 0; runGreen = 0; }
    cum += cur.pnl;
    if (cum > peak) { peak = cum; peakDay = k; }
    const dd = peak - cum;
    if (dd > maxDd) { maxDd = dd; maxDdDays = Math.round((k - peakDay) / 86400); maxDdPct = (startingEquity + peak) > 0 ? dd / (startingEquity + peak) * 100 : 0; }
  }
  // Weeks and months, including zero-P&L periods in the window.
  let weekGreen = 0, weekN = 0;
  for (let w = weekKey(startDay); w <= endDay; w += 7 * 86400) {
    let sum = 0;
    for (let d = w; d < w + 7 * 86400; d += 86400) { if (d >= startDay && d <= endDay) sum += pnlByDay.get(d) || 0; }
    weekN++; if (sum > 0) weekGreen++;
  }
  let monthGreen = 0, monthN = 0;
  for (let m = monthKey(startDay); m <= monthKey(endDay); m = nextMonth(m)) {
    let sum = 0;
    for (const [k, v] of pnlByDay) { if (monthKey(k) === m) sum += v; }
    monthN++; if (sum > 0) monthGreen++;
  }
  const avgWin = wins ? gp / wins : 0, avgLoss = losses ? gl / losses : 0;
  const winRate = tradesN ? wins / tradesN : null;
  const tradedShare = tradedDays / nDays;
  const dayTradeCounts = days.map(function (k) { return (byDay.get(k) || { trades: 0 }).trades; });
  // What win rate would make more than half of all calendar days green, using
  // the actual daily trade counts and the observed net avgWin/avgLoss sizes.
  function winRateForGreenShare(denom) {
    if (!(avgWin > 0 && avgLoss > 0) || denom <= 0 || tradedDays === 0) return null;
    for (let p = 0.001; p <= 1.0001; p += 0.001) {
      let green = 0;
      for (const k of dayTradeCounts) {
        if (k === 0) continue;
        const need = Math.floor(k * avgLoss / (avgWin + avgLoss)) + 1;
        let prob = 0;
        for (let w = need; w <= k; w++) {
          let c = 1;
          for (let i = 1; i <= w; i++) c = c * (k - i + 1) / i;
          prob += c * Math.pow(p, w) * Math.pow(1 - p, k - w);
        }
        green += prob;
      }
      if (green / denom > 0.5) return p;
    }
    return null;
  }
  const needWinMajority = tradedShare > 0.5 ? winRateForGreenShare(nDays) : null;
  const needWinMajorityTraded = winRateForGreenShare(tradedDays);
  return {
    window: { start_utc: new Date(startTs * 1000).toISOString().replace('.000Z', 'Z'), end_utc: new Date(endTs * 1000).toISOString().replace('.000Z', 'Z'), days: nDays },
    trades: tradesN, trades_per_day: tradesN / nDays,
    share_days_with_trade: tradedShare, share_days_green: greenDays / nDays,
    share_traded_days_green: tradedDays ? greenDays / tradedDays : 0,
    share_weeks_green: weekGreen / weekN, weeks: weekN,
    share_months_green: monthGreen / monthN, months: monthN,
    longest_losing_streak_days: largestLoss, longest_green_streak_days: largestGreen,
    worst_giveback_usd: maxDd, worst_giveback_pct: maxDdPct, worst_giveback_days: maxDdDays,
    win_rate: winRate, wins: wins, losses: losses, avg_win: avgWin, avg_loss: avgLoss,
    avg_win_loss_ratio: avgLoss > 0 ? avgWin / avgLoss : null,
    avg_fee_per_trade: tradesN ? fees / tradesN : 0,
    avg_notional: tradesN && notional ? notional / tradesN : null,
    avg_cost_pct_notional: notional ? fees / notional * 100 : null,
    break_even_win_rate: (avgWin + avgLoss) > 0 ? avgLoss / (avgWin + avgLoss) : null,
    required_win_loss_ratio_at_actual_win_rate: winRate ? (1 - winRate) / winRate : null,
    required_win_rate_for_majority_green_days: needWinMajority,
    required_win_rate_for_majority_traded_days: needWinMajorityTraded,
    green_day_possible: tradedShare > 0.5
  };
}

function trendProfile(label, params, bars, key) {
  const series = [{ key: key, label: key, bars: bars }];
  const start = bars[0].t, end = bars[bars.length - 1].t;
  const r = core.simulateTrend(params, series, start, end, {
    track: true, startingBalance: 10000, leverage: 1, leverageMax: 1, riskPct: 0.01,
    slippage: 0.0005, takerFee: 0.004, makerFee: 0.0016, cache: {}
  });
  return { label: label, source: 'single live profile setting (no variant grid exists for this profile)', stats: dailyStats(r.trade_log, start, end, 10000) };
}

function partC() {
  const out = [];
  // 1) Bot 1: published v2 backtest trade list (BTC/ETH, 4h, fixed 5% stop).
  const b1 = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'backtest', 'results.json'), 'utf8'));
  const b1Start = Math.floor(Date.parse(b1.data.start_utc.replace(' UTC', 'Z').replace(' ', 'T')) / 1000);
  const b1End = Math.floor(Date.parse(b1.data.end_utc.replace(' UTC', 'Z').replace(' ', 'T')) / 1000);
  out.push({ bot: 'crypto-btc-eth', profile: 'crypto-btceth-v2', label: 'Bot 1 v2 (BTC/ETH, 4h, 5% stop)', source: 'existing published backtest trade list (one setting)', stats: dailyStats(b1.trade_list, b1Start, b1End, 10000) });
  // 2) crypto-xrp: live crypto profile on XRP 4h.
  out.push(Object.assign({ bot: 'crypto-xrp', profile: 'crypto' }, trendProfile('XRP 4h live profile', { entry_ma: 100, exit_ma: 100, breakout: 55, slope_lb: 5, stop_atr: 3.0, atr_period: 14, fee_mode: 'taker' }, decodeFile('xrp-4h.json').bars, 'XRP/USD')));
  // 3) stock-nvda: live stock profile on NVDA daily.
  out.push(Object.assign({ bot: 'stock-nvda', profile: 'stock' }, trendProfile('NVDA daily live profile', { entry_ma: 50, exit_ma: 50, breakout: 20, slope_lb: 5, stop_atr: 3.0, atr_period: 14, fee_mode: 'taker' }, decodeFile('nvda-1d.json').bars, 'NVDA')));
  // 4) forex-eurusd: live forex trend profile on EUR/USD daily.
  out.push(Object.assign({ bot: 'forex-eurusd', profile: 'forex' }, trendProfile('EUR/USD daily live profile', { entry_ma: 50, exit_ma: 50, breakout: 20, slope_lb: 5, stop_atr: 2.5, atr_period: 14, fee_mode: 'taker' }, decodeFile('eurusd-1d.json').bars, 'EUR/USD')));
  // 5) crypto-xrp-15m: live crypto profile on XRP 15m (12 months of data).
  out.push(Object.assign({ bot: 'crypto-xrp-15m', profile: 'crypto' }, trendProfile('XRP 15m live profile', { entry_ma: 100, exit_ma: 100, breakout: 55, slope_lb: 5, stop_atr: 3.0, atr_period: 14, fee_mode: 'taker' }, decodeFile('xrp-15m.json').bars, 'XRP/USD')));
  // 6) forex-orb: median variant of the 24-setting ORB grid, tune + prove.
  const orbData = core.loadOrbDataset();
  const orbAxis = splits.orbAxis(orbData);
  const orbSp = splits.makeSplits(orbAxis.t0, orbAxis.t1);
  const orbSettings2 = orbSettings();
  const orbFit = orbSettings2.map(function (st) {
    const tune = scoreCoins(orbData.map(function (s) { return core.simulateOrb(st, s, orbSp.tune.start, orbSp.tune.end, { slippage: ORB_SLIP }); }));
    const prove = scoreCoins(orbData.map(function (s) { return core.simulateOrb(st, s, orbSp.prove.start, orbSp.prove.end, { slippage: ORB_SLIP }); }));
    return { st: st, fitness: Math.min(tune, prove) };
  }).sort(function (a, b) { return a.fitness - b.fitness; });
  const orbMed = orbFit[Math.floor(orbFit.length / 2)];
  const orbTrades = [];
  for (const name of ['tune', 'prove']) {
    for (const s of orbData) {
      const r = core.simulateOrb(orbMed.st, s, orbSp[name].start, orbSp[name].end, { slippage: ORB_SLIP });
      for (const tr of r.trade_log) orbTrades.push(tr);
    }
  }
  const orbStats = dailyStats(orbTrades, orbSp.tune.start, orbSp.prove.end, 30000);
  orbStats.avg_cost_pct_notional = null; // explicit fee field is 0; spread + 5 bps slippage are inside the fills
  out.push({ bot: 'forex-orb', profile: 'forex-orb', label: 'ORB median of 24 settings (3 pairs)', source: 'median ORB setting by tune/prove fitness; no taker fee, spread + 5 bps slippage embedded', median_params: orbMed.st, median_fitness: orbMed.fitness, stats: orbStats });
  // 7) crypto-btc-day: median day-rule variant (671 settings) on BTC/USD, tune + prove.
  const dayDoc = readJson('day-crypto-20261229-1.json');
  const daySorted = dayDoc.variants.slice().sort(function (a, b) { return a.fitness - b.fitness; });
  const dayMed = daySorted[Math.floor(daySorted.length / 2)];
  const dayData = core.loadDayDataset();
  const dayFix = dayDoc.cost_model.risk;
  const dayTrades = [];
  for (const name of ['tune', 'prove']) {
    const b = dayDoc.blocks[name];
    const r = core.simulateDay(dayMed.params, dayData['BTC/USD'].bars15, dayData['BTC/USD'].bars4, b.start, b.end, {
      pair: 'BTC/USD', track: true, startingBalance: 10000, leverage: dayFix.leverage, leverageMax: dayFix.leverage_max,
      riskMode: dayFix.risk_mode, riskValue: dayFix.risk_value, confirmEntryBars: dayFix.confirm_entry_bars,
      freshBreakout4h: dayFix.fresh_breakout_4h, freshWindow15m: dayFix.fresh_window_15m,
      slippage: 0.0005, takerFee: 0.004, makerFee: 0.0016
    });
    for (const tr of r.trade_log) dayTrades.push(tr);
  }
  out.push({ bot: 'crypto-btc-day', profile: 'crypto-daytrade', label: 'Day median variant (BTC/USD, 15m)', source: 'median of 671 saved day-rule variants by tune/prove fitness; $250 risk, 2x, confirm/per exit as saved', median_params: dayMed.params, median_fitness: dayMed.fitness, stats: dailyStats(dayTrades, dayDoc.blocks.tune.start, dayDoc.blocks.prove.end, 10000) });
  return out;
}

const args = process.argv.slice(2);
function argVal(name) { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : null; }
const part = (argVal('--part') || 'B').toUpperCase();
const only = argVal('--family');
let result;
if (part === 'B') result = partB(only);
else if (part === 'C') result = partC();
else throw new Error('use --part B or --part C');
process.stdout.write(JSON.stringify(result, null, 2) + '\n');
