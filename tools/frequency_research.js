/* Intraday frequency research harness (research only, no live bot code).
 *
 * Tests rule families that can trade several times a day on 5m and 15m crypto
 * candles with honest fills and costs:
 *   - signal on a closed candle, entry/exit at the next candle open
 *   - intrabar stop at the stop price (open if gapped)
 *   - fees on every fill (Binance spot 0.10% taker, both sides)
 *   - measured slippage per fill against the trade
 *   - 1% of equity risked to the stop, notional capped at 1x equity, no leverage
 *   - one position at a time; short side pays 8%/yr borrow (paper assumption)
 *
 * Families: donchian volatility/momentum breakout (with optional trend and
 * volume filters), z-score mean reversion, RSI mean reversion, session opening
 * range breakout, time-of-day momentum/reversal around 8h funding anchors,
 * momentum bursts and ATR-stretch reversal.
 *
 * Usage:
 *   node tools/frequency_research.js --tf 15m --family breakout --blocks tune,prove
 */

'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'data', 'research_intraday');
const OUT_DIR = path.join(ROOT, 'data', 'research_frequency');

let FEE = 0.0010;             // Binance spot taker 0.10% per fill (overridable for a fee-free raw-edge check)
let SLIP_SCALE = 1;
const BORROW_ANNUAL = 0.08;   // paper short borrow estimate
const RISK_PCT = 0.01;
const START_BALANCE = 10000.0;

const DEFAULT_SLIP = 0.000155;
const SLIP = { BTC: 0.000030, ETH: 0.000075, SOL: 0.000132, XRP: 0.000155, BNB: 0.000155, DOGE: 0.000155, ADA: 0.000155 };

const COINS = ['BTC', 'ETH', 'SOL', 'XRP', 'BNB', 'DOGE', 'ADA'];
const COIN5 = ['BTC', 'ETH', 'SOL', 'XRP'];

// Splits chosen before any result was seen.
const BLOCKS = {
  '15m': {
    tune: ['2021-01-01', '2023-06-30T23:45:00Z'],
    prove: ['2023-07-01', '2024-12-31T23:45:00Z'],
    sealed: ['2025-01-01', '2026-11-30T23:45:00Z'],
  },
  '5m': {
    tune: ['2022-01-01', '2023-06-30T23:55:00Z'],
    prove: ['2023-07-01', '2024-12-31T23:55:00Z'],
    sealed: ['2025-01-01', '2026-11-30T23:55:00Z'],
  },
};

function parseArgs() {
  const out = {};
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const m = a.match(/^--([^=]+)=(.*)$/);
    if (m) out[m[1]] = m[2];
    else if (a.startsWith('--') && i + 1 < argv.length && !argv[i + 1].startsWith('--')) { out[a.slice(2)] = argv[++i]; }
  }
  return out;
}

function iso(s) { return Math.floor(Date.parse(s.length <= 10 ? s + 'T00:00:00Z' : s) / 1000); }

function loadCsv(tf, coin) {
  const p = path.join(DATA_DIR, `${coin}USDT_${tf}.csv`);
  const text = fs.readFileSync(p, 'utf8');
  const lines = text.split('\n');
  const n = lines.length - 1;
  const t = new Float64Array(n), o = new Float64Array(n), h = new Float64Array(n),
    l = new Float64Array(n), c = new Float64Array(n), v = new Float64Array(n);
  let k = 0;
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i];
    if (!line) continue;
    const p = line.split(',');
    t[k] = +p[0]; o[k] = +p[1]; h[k] = +p[2]; l[k] = +p[3]; c[k] = +p[4]; v[k] = +p[5];
    k++;
  }
  return { coin, tf, n: k, t, o, h, l, c, v, ind: {} };
}

function findIdx(data, ts) {
  let lo = 0, hi = data.n;
  while (lo < hi) { const m = (lo + hi) >> 1; if (data.t[m] < ts) lo = m + 1; else hi = m; }
  return lo;
}

function smaArr(d, period) {
  const key = `sma${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  let sum = 0;
  for (let i = 0; i < d.n; i++) {
    sum += d.c[i];
    if (i >= period) sum -= d.c[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  d.ind[key] = out;
  return out;
}

function atrArr(d, period) {
  const key = `atr${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  let sum = 0;
  const tr = new Float64Array(d.n);
  for (let i = 0; i < d.n; i++) {
    if (i === 0) tr[i] = d.h[i] - d.l[i];
    else tr[i] = Math.max(d.h[i] - d.l[i], Math.abs(d.h[i] - d.c[i - 1]), Math.abs(d.l[i] - d.c[i - 1]));
    sum += tr[i];
    if (i >= period) sum -= tr[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  d.ind[key] = out;
  return out;
}

function rollingMaxPrior(d, period) {
  const key = `rmax${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  const dq = new Int32Array(d.n);
  let head = 0, tail = 0;
  for (let i = 0; i < d.n; i++) {
    if (i - 1 >= 0) {
      while (tail > head && d.h[dq[tail - 1]] <= d.h[i - 1]) tail--;
      dq[tail++] = i - 1;
    }
    while (tail > head && dq[head] < i - period) head++;
    if (i >= period) out[i] = d.h[dq[head]];
  }
  d.ind[key] = out;
  return out;
}

function rollingMinPrior(d, period) {
  const key = `rmin${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  const dq = new Int32Array(d.n);
  let head = 0, tail = 0;
  for (let i = 0; i < d.n; i++) {
    if (i - 1 >= 0) {
      while (tail > head && d.l[dq[tail - 1]] >= d.l[i - 1]) tail--;
      dq[tail++] = i - 1;
    }
    while (tail > head && dq[head] < i - period) head++;
    if (i >= period) out[i] = d.l[dq[head]];
  }
  d.ind[key] = out;
  return out;
}

function stdArr(d, period) {
  const key = `std${period}`;
  if (d.ind[key]) return d.ind[key];
  const sma = smaArr(d, period);
  const out = new Float64Array(d.n).fill(NaN);
  for (let i = period - 1; i < d.n; i++) {
    let s = 0;
    const m = sma[i];
    for (let k = i - period + 1; k <= i; k++) { const x = d.c[k] - m; s += x * x; }
    out[i] = Math.sqrt(s / period);
  }
  d.ind[key] = out;
  return out;
}

function rsiArr(d, period) {
  const key = `rsi${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  let ag = 0, al = 0;
  for (let i = 1; i < d.n; i++) {
    const ch = d.c[i] - d.c[i - 1];
    const g = ch > 0 ? ch : 0, ls = ch < 0 ? -ch : 0;
    if (i <= period) { ag += g; al += ls; }
    else { ag = (ag * (period - 1) + g) / period; al = (al * (period - 1) + ls) / period; }
    if (i >= period) out[i] = al === 0 ? 100 : 100 - 100 / (1 + ag / al);
  }
  d.ind[key] = out;
  return out;
}

function avgVolArr(d, period) {
  const key = `avgvol${period}`;
  if (d.ind[key]) return d.ind[key];
  const out = new Float64Array(d.n).fill(NaN);
  let sum = 0;
  for (let i = 0; i < d.n; i++) {
    sum += d.v[i];
    if (i >= period) sum -= d.v[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  d.ind[key] = out;
  return out;
}

function buildSignal(d, p) {
  const fam = p.family;
  const atr = atrArr(d, p.atrPeriod || 14);
  if (fam === 'breakout') {
    const hi = rollingMaxPrior(d, p.lookback);
    const lo = rollingMinPrior(d, p.lookback);
    const trend = p.trendMa ? smaArr(d, p.trendMa) : null;
    const volAvg = p.volFactor ? avgVolArr(d, p.volLookback || 20) : null;
    const exitMa = p.exitMa ? smaArr(d, p.exitMa) : null;
    return {
      atr,
      entry(i) {
        if (!(d.c[i] > 0) || Number.isNaN(hi[i])) return 0;
        if (volAvg && !(volAvg[i] > 0 && d.v[i] >= volAvg[i] * p.volFactor)) return 0;
        if (d.c[i] > hi[i] && (!trend || d.c[i] > trend[i])) return 1;
        if (d.c[i] < lo[i] && (!trend || d.c[i] < trend[i])) return -1;
        return 0;
      },
      exit(i, side) {
        if (p.exitType === 'opposite') return side > 0 ? d.c[i] < lo[i] : d.c[i] > hi[i];
        if (p.exitType === 'ma') {
          if (!exitMa || Number.isNaN(exitMa[i])) return false;
          return side > 0 ? d.c[i] < exitMa[i] : d.c[i] > exitMa[i];
        }
        return false;
      },
    };
  }
  if (fam === 'zmean') {
    const sma = smaArr(d, p.lookback);
    const std = stdArr(d, p.lookback);
    return {
      atr,
      entry(i) {
        if (Number.isNaN(std[i]) || std[i] <= 0) return 0;
        const z = (d.c[i] - sma[i]) / std[i];
        if (z <= -p.zThresh) return 1;
        if (z >= p.zThresh) return -1;
        return 0;
      },
      exit(i, side) { return p.exitType === 'sma' ? (side > 0 ? d.c[i] >= sma[i] : d.c[i] <= sma[i]) : false; },
    };
  }
  if (fam === 'rsi') {
    const rsi = rsiArr(d, p.rsiPeriod);
    return {
      atr,
      entry(i) {
        if (Number.isNaN(rsi[i])) return 0;
        if (rsi[i] <= p.rsiLow) return 1;
        if (rsi[i] >= p.rsiHigh) return -1;
        return 0;
      },
      exit(i, side) { return p.exitType === 'rsi50' ? (side > 0 ? rsi[i] >= 50 : rsi[i] <= 50) : false; },
    };
  }
  if (fam === 'orb') {
    const barSec = d.tf === '5m' ? 300 : 900;
    const sessSec = 8 * 3600;
    const startOff = (p.startHour || 0) * 3600;
    const rangeBars = p.rangeBars;
    return {
      atr,
      sessionState(i) {
        const tod = ((d.t[i] + startOff) % 86400 + 86400) % 86400;
        return { sid: Math.floor((d.t[i] - startOff) / sessSec), into: Math.floor(tod / barSec) };
      },
      entry(i) {
        const st = this.sessionState(i);
        if (st.into < rangeBars) return 0;
        const s0 = i - st.into, e0 = s0 + rangeBars - 1;
        if (e0 >= d.n) return 0;
        let rh = -Infinity, rl = Infinity;
        for (let k = s0; k <= e0; k++) { if (d.h[k] > rh) rh = d.h[k]; if (d.l[k] < rl) rl = d.l[k]; }
        if (d.c[i] > rh) return 1;
        if (d.c[i] < rl) return -1;
        return 0;
      },
      exit(i) {
        if (p.exitType !== 'session' || i + 1 >= d.n) return false;
        return this.sessionState(i + 1).sid !== this.sessionState(i).sid;
      },
      rangeAt(i) {
        const st = this.sessionState(i);
        const s0 = i - st.into, e0 = s0 + rangeBars - 1;
        let rh = -Infinity, rl = Infinity;
        for (let k = s0; k <= e0 && k < d.n; k++) { if (d.h[k] > rh) rh = d.h[k]; if (d.l[k] < rl) rl = d.l[k]; }
        return { rh, rl, sid: st.sid };
      },
    };
  }
  if (fam === 'tod') {
    const barSec = d.tf === '5m' ? 300 : 900;
    const anchorSec = 8 * 3600;
    return {
      atr,
      entry(i) {
        const endSec = d.t[i] + barSec;
        if (endSec % anchorSec !== 0) return 0;
        const lb = p.lookbackBars;
        if (i - lb < 0) return 0;
        const ret = d.c[i] / d.c[i - lb] - 1;
        if (ret === 0) return 0;
        const dir = ret > 0 ? 1 : -1;
        return p.direction === 'reversal' ? -dir : dir;
      },
      exit() { return false; },
    };
  }
  if (fam === 'ignite') {
    const volAvg = p.volFactor ? avgVolArr(d, p.volLookback || 20) : null;
    return {
      atr,
      entry(i) {
        if (i < 1 || Number.isNaN(atr[i - 1]) || atr[i - 1] <= 0) return 0;
        const ch = d.c[i] - d.c[i - 1];
        if (volAvg && !(volAvg[i] > 0 && d.v[i] >= volAvg[i] * p.volFactor)) return 0;
        if (ch >= p.kAtr * atr[i - 1]) return 1;
        if (ch <= -p.kAtr * atr[i - 1]) return -1;
        return 0;
      },
      exit() { return false; },
    };
  }
  if (fam === 'stretch') {
    const sma = smaArr(d, p.exitMa || 20);
    return {
      atr,
      entry(i) {
        const lb = p.stretchBars || 1;
        if (i < lb || Number.isNaN(atr[i - 1]) || atr[i - 1] <= 0) return 0;
        const ch = d.c[i] - d.c[i - lb];
        if (ch <= -p.kAtr * atr[i - 1]) return 1;
        if (ch >= p.kAtr * atr[i - 1]) return -1;
        return 0;
      },
      exit(i, side) { return p.exitType === 'sma' ? (side > 0 ? d.c[i] >= sma[i] : d.c[i] <= sma[i]) : false; },
    };
  }
  throw new Error('unknown family ' + fam);
}

function simulate(d, p, startTs, endTs, slip) {
  const sig = buildSignal(d, p);
  const i0 = findIdx(d, startTs);
  const iEnd = findIdx(d, endTs + 1);
  const fee = FEE;
  const riskPct = RISK_PCT;
  const stopAtr = p.stopAtr || 0;
  const exitType = p.exitType || 'none';
  const targetR = p.targetR || 0;
  const timeBars = p.timeBars || 0;
  const trailAtr = p.trailAtr || 0;
  const holdBars = p.holdBars || 0;
  const useSessionRangeStop = p.family === 'orb' && p.stopMode === 'range';
  const startOff = (p.startHour || 0) * 3600;
  const sessSec = 8 * 3600;
  let cash = START_BALANCE;
  let equity = START_BALANCE;
  let peak = START_BALANCE;
  let maxDD = 0;
  let pos = null;
  let pendingEntry = 0;
  let pendingEntryRange = null;
  let pendingExit = false;
  const trades = [];

  function equityAt(i) {
    if (!pos) return cash;
    return pos.side > 0 ? cash + pos.qty * d.c[i] : cash - pos.qty * d.c[i];
  }

  function openPos(i, side, range) {
    const rawOpen = d.o[i];
    const entry = side > 0 ? rawOpen * (1 + slip) : rawOpen * (1 - slip);
    let stop;
    if (useSessionRangeStop && range) {
      stop = side > 0 ? Math.min(range.rl, entry * 0.999) : Math.max(range.rh, entry * 1.001);
    } else {
      const a = sig.atr[i - 1];
      if (Number.isNaN(a) || a <= 0) return false;
      stop = side > 0 ? entry - stopAtr * a : entry + stopAtr * a;
    }
    if (side > 0 ? !(stop > 0 && stop < entry) : !(stop > entry)) return false;
    const eq = cash;
    const stopDist = Math.abs(entry - stop);
    const lossUnit = stopDist + entry * fee + stop * fee;
    let qty = (eq * riskPct) / lossUnit;
    const maxQty = eq / (entry * (1 + fee));
    if (qty > maxQty) qty = maxQty;
    if (!(qty > 0)) return false;
    const notional = qty * entry;
    const efee = notional * fee;
    if (side > 0) cash -= notional + efee; else cash += notional - efee;
    const aRef = sig.atr[i - 1];
    pos = {
      side, entry, stop, qty, entryFee: efee, entryT: d.t[i], entryIdx: i, bars: 0,
      peak: entry, trough: entry, atrRef: Number.isNaN(aRef) ? stopDist / Math.max(stopAtr, 0.001) : aRef,
      target: targetR > 0 ? (side > 0 ? entry + targetR * stopDist : entry - targetR * stopDist) : 0,
      borrow: 0, lastT: d.t[i],
    };
    return true;
  }

  function closePos(i, priceRaw, reason) {
    const price = pos.side > 0 ? priceRaw * (1 - slip) : priceRaw * (1 + slip);
    const notionalOut = pos.qty * price;
    const xfee = notionalOut * fee;
    let pnl;
    const cost = pos.qty * pos.entry;
    if (pos.side > 0) {
      cash += notionalOut - xfee;
      pnl = notionalOut - cost - pos.entryFee - xfee - pos.borrow;
    } else {
      cash -= notionalOut + xfee;
      pnl = cost - notionalOut - pos.entryFee - xfee - pos.borrow;
    }
    trades.push({ side: pos.side, entryT: pos.entryT, exitT: d.t[i], entry: pos.entry, exit: price,
      qty: pos.qty, pnl, pnlPct: pnl / cost * 100, fees: pos.entryFee + xfee, borrow: pos.borrow,
      bars: pos.bars, reason });
    pos = null;
    pendingExit = false;
  }

  for (let i = i0; i < iEnd; i++) {
    const sid = p.family === 'orb' ? Math.floor((d.t[i] - startOff) / sessSec) : null;
    if (!pos && pendingEntry !== 0) {
      if (!(p.family === 'orb' && p.lastTradeSid === sid)) {
        if (openPos(i, pendingEntry, pendingEntryRange) && p.family === 'orb') p.lastTradeSid = sid;
      }
      pendingEntry = 0; pendingEntryRange = null;
    }
    if (pos) {
      if (pendingExit) {
        closePos(i, d.o[i], pos.pendingReason || 'signal');
      } else if ((timeBars > 0 && pos.bars >= timeBars) || (holdBars > 0 && pos.bars >= holdBars)) {
        closePos(i, d.o[i], 'time');
      }
      if (pos) {
        const dt = d.t[i] - pos.lastT;
        if (pos.side < 0 && dt > 0) {
          const b = pos.qty * pos.entry * BORROW_ANNUAL * dt / 86400;
          pos.borrow += b; cash -= b;
        }
        pos.lastT = d.t[i];
        let stopEff = pos.stop;
        if (trailAtr > 0) {
          stopEff = pos.side > 0 ? Math.max(stopEff, pos.peak - trailAtr * pos.atrRef)
                                 : Math.min(stopEff, pos.trough + trailAtr * pos.atrRef);
        }
        if (pos.side > 0) {
          if (d.o[i] <= stopEff) closePos(i, d.o[i], 'stop_gap');
          else if (d.l[i] <= stopEff) closePos(i, stopEff, 'stop');
        } else {
          if (d.o[i] >= stopEff) closePos(i, d.o[i], 'stop_gap');
          else if (d.h[i] >= stopEff) closePos(i, stopEff, 'stop');
        }
        if (pos) {
          let hitTarget = false;
          if (pos.target > 0) {
            if (pos.side > 0 ? d.h[i] >= pos.target : d.l[i] <= pos.target) hitTarget = true;
          }
          if (pos.side > 0) { if (d.h[i] > pos.peak) pos.peak = d.h[i]; }
          else { if (d.l[i] < pos.trough) pos.trough = d.l[i]; }
          if (hitTarget) {
            pendingExit = true; pos.pendingReason = 'target';
          } else if (exitType && exitType !== 'trail' && exitType !== 'target' && exitType !== 'time' && exitType !== 'none') {
            if (sig.exit(i, pos.side)) { pendingExit = true; pos.pendingReason = 'exit'; }
          }
          pos.bars++;
        }
      }
    }
    if (!pos && i + 1 < iEnd) {
      if (!(p.family === 'orb' && p.lastTradeSid === sid)) {
        const e = sig.entry(i);
        if (e) {
          pendingEntry = e;
          if (p.family === 'orb' && useSessionRangeStop) pendingEntryRange = sig.rangeAt(i);
        }
      }
    }
    equity = pos ? equityAt(i) : cash;
    if (equity > peak) peak = equity;
    const dd = (peak - equity) / peak * 100;
    if (dd > maxDD) maxDD = dd;
  }
  if (pos) {
    closePos(Math.max(i0, iEnd - 1), d.c[Math.max(i0, iEnd - 1)], 'end');
    equity = cash;
  }
  if (p.family === 'orb') delete p.lastTradeSid;

  let wins = 0, grossWin = 0, grossLoss = 0, fees = 0;
  const pnls = [];
  for (const tr of trades) {
    if (tr.pnl > 0) { wins++; grossWin += tr.pnl; } else grossLoss += -tr.pnl;
    fees += tr.fees + tr.borrow;
    pnls.push(tr.pnlPct);
  }
  pnls.sort((a, b) => a - b);
  const med = pnls.length ? (pnls.length % 2 ? pnls[pnls.length >> 1] : (pnls[pnls.length / 2 - 1] + pnls[pnls.length / 2]) / 2) : 0;
  const days = Math.max((endTs - startTs) / 86400, 1);
  let bh = null;
  const firstBar = i0 < d.n ? d.o[i0] : null;
  const lastBar = iEnd - 1 >= 0 && iEnd - 1 < d.n ? d.c[iEnd - 1] : null;
  if (firstBar && lastBar) bh = (lastBar * (1 - slip) / (firstBar * (1 + slip)) - 1) * 100;
  return {
    trades: trades.length, winRate: trades.length ? wins / trades.length * 100 : 0,
    returnPct: (equity / START_BALANCE - 1) * 100, equity,
    pf: grossLoss > 0 ? grossWin / grossLoss : (grossWin > 0 ? 999 : 0),
    maxDD, medianTradePct: med, fees, tradesPerDay: trades.length / days,
    avgWin: wins ? grossWin / wins : 0, avgLoss: trades.length - wins ? grossLoss / (trades.length - wins) : 0,
    bh, days, exitKinds: trades.reduce((m, t) => { m[t.reason] = (m[t.reason] || 0) + 1; return m; }, {}),
  };
}

function gridFor(family) {
  const out = [];
  if (family === 'breakout') {
    for (const lookback of [10, 20, 40, 60]) {
      for (const stopAtr of [1, 1.5, 2, 3]) {
        for (const ex of [
          { exitType: 'trail', trailAtr: 2 }, { exitType: 'trail', trailAtr: 3 },
          { exitType: 'time', timeBars: 8 }, { exitType: 'time', timeBars: 16 }, { exitType: 'time', timeBars: 32 },
          { exitType: 'target', targetR: 1.5 }, { exitType: 'target', targetR: 2 },
          { exitType: 'opposite' },
        ]) out.push({ family: 'breakout', lookback, atrPeriod: 14, stopAtr, ...ex });
      }
    }
    for (const lookback of [20, 40]) {
      for (const stopAtr of [1.5, 2, 3]) {
        for (const ex of [
          { exitType: 'trail', trailAtr: 2 }, { exitType: 'time', timeBars: 16 },
          { exitType: 'target', targetR: 1.5 }, { exitType: 'opposite' },
        ]) {
          out.push({ family: 'breakout', lookback, atrPeriod: 14, stopAtr, trendMa: 100, ...ex });
          out.push({ family: 'breakout', lookback, atrPeriod: 14, stopAtr, volFactor: 1.5, volLookback: 20, ...ex });
          out.push({ family: 'breakout', lookback, atrPeriod: 14, stopAtr, trendMa: 100, volFactor: 1.5, volLookback: 20, ...ex });
          out.push({ family: 'breakout', lookback, atrPeriod: 14, stopAtr, exitType: 'ma', exitMa: 100 });
        }
      }
    }
  } else if (family === 'zmean') {
    for (const lookback of [20, 50, 100]) {
      for (const zThresh of [1.5, 2, 2.5]) {
        for (const stopAtr of [1.5, 2, 3]) {
          for (const ex of [
            { exitType: 'sma' }, { exitType: 'target', targetR: 0.5 }, { exitType: 'target', targetR: 1 },
            { exitType: 'time', timeBars: 8 }, { exitType: 'time', timeBars: 16 }, { exitType: 'time', timeBars: 32 },
            { exitType: 'trail', trailAtr: 2 },
          ]) out.push({ family: 'zmean', lookback, zThresh, atrPeriod: 14, stopAtr, ...ex });
        }
      }
    }
  } else if (family === 'rsi') {
    for (const rsiPeriod of [7, 14]) {
      for (const [rsiLow, rsiHigh] of [[20, 80], [30, 70]]) {
        for (const stopAtr of [1.5, 2, 3]) {
          for (const ex of [
            { exitType: 'rsi50' }, { exitType: 'target', targetR: 1 },
            { exitType: 'time', timeBars: 8 }, { exitType: 'time', timeBars: 16 },
          ]) out.push({ family: 'rsi', rsiPeriod, rsiLow, rsiHigh, atrPeriod: 14, stopAtr, ...ex });
        }
      }
    }
  } else if (family === 'orb') {
    for (const startHour of [0, 8, 16]) {
      for (const rangeBars of [3, 6, 12]) {
        for (const stopMode of ['range', 'atr']) {
          const base = { family: 'orb', startHour, rangeBars, atrPeriod: 14, stopMode, stopAtr: 1.5 };
          for (const ex of [
            { exitType: 'session' }, { exitType: 'target', targetR: 1.5 }, { exitType: 'target', targetR: 2 },
            { exitType: 'trail', trailAtr: 2 }, { exitType: 'time', timeBars: 8 }, { exitType: 'time', timeBars: 16 },
          ]) out.push({ ...base, ...ex });
        }
      }
    }
  } else if (family === 'tod') {
    for (const lookbackHours of [1, 2, 4, 8]) {
      for (const direction of ['momentum', 'reversal']) {
        for (const holdHours of [1, 2, 4, 8]) {
          for (const stopAtr of [2, 4]) out.push({ family: 'tod', lookbackHours, direction, holdHours, stopAtr });
        }
      }
    }
  } else if (family === 'ignite') {
    for (const kAtr of [0.5, 1, 1.5, 2]) {
      for (const stopAtr of [1.5, 2, 3]) {
        for (const ex of [
          { exitType: 'trail', trailAtr: 2 }, { exitType: 'time', timeBars: 4 },
          { exitType: 'time', timeBars: 8 }, { exitType: 'target', targetR: 1 },
          { exitType: 'target', targetR: 2 },
        ]) out.push({ family: 'ignite', kAtr, atrPeriod: 14, stopAtr, ...ex });
        out.push({ family: 'ignite', kAtr, atrPeriod: 14, stopAtr, volFactor: 2, volLookback: 20, exitType: 'time', timeBars: 8 });
        out.push({ family: 'ignite', kAtr, atrPeriod: 14, stopAtr, volFactor: 2, volLookback: 20, exitType: 'trail', trailAtr: 2 });
      }
    }
  } else if (family === 'stretch') {
    for (const stretchBars of [1, 2, 3, 6]) {
      for (const kAtr of [1, 1.5, 2, 3]) {
        for (const stopAtr of [1.5, 2, 3]) {
          for (const ex of [
            { exitType: 'sma', exitMa: 20 }, { exitType: 'target', targetR: 0.5 },
            { exitType: 'target', targetR: 1 }, { exitType: 'time', timeBars: 4 },
            { exitType: 'time', timeBars: 8 }, { exitType: 'trail', trailAtr: 2 },
          ]) out.push({ family: 'stretch', stretchBars, kAtr, atrPeriod: 14, stopAtr, ...ex });
        }
      }
    }
  } else throw new Error('unknown family ' + family);
  return out;
}

function applyTf(p, tf) {
  const barsPerHour = tf === '5m' ? 12 : 4;
  const q = { ...p };
  if (p.family === 'tod') { q.lookbackBars = p.lookbackHours * barsPerHour; q.holdBars = p.holdHours * barsPerHour; }
  return q;
}

const CASES = { '15m': {}, '5m': {} };

function evalVariant(coins, tf, p, blockName, slipFor) {
  const res = {};
  for (const coin of coins) {
    const d = CASES[tf][coin];
    const [a, b] = BLOCKS[tf][blockName].map(iso);
    res[coin] = simulate(d, { ...p }, a, b, slipFor(coin));
  }
  return res;
}

function summarizeFamily(tf, family, coins, blockName) {
  const grid = gridFor(family).map(p => applyTf(p, tf));
  const slipFor = c => (SLIP[c] || DEFAULT_SLIP) * SLIP_SCALE;
  const rows = [];
  for (const p of grid) rows.push({ p, r: evalVariant(coins, tf, p, blockName, slipFor) });
  return { tf, family, blockName, coins, rows };
}

function main() {
  const args = parseArgs();
  if (args.fee !== undefined) FEE = +args.fee;
  if (args.slipScale !== undefined) SLIP_SCALE = +args.slipScale;
  const tf = args.tf || '15m';
  const family = args.family || 'breakout';
  const coins = args.coins ? args.coins.split(',') : (tf === '5m' ? COIN5 : COINS);
  const blocks = (args.blocks || 'tune').split(',');
  const maxShow = args.show ? +args.show : 15;
  if (!fs.existsSync(OUT_DIR)) fs.mkdirSync(OUT_DIR, { recursive: true });
  for (const coin of coins) CASES[tf][coin] = loadCsv(tf, coin);
  const all = [];
  for (const blockName of blocks) {
    const t0 = Date.now();
    const out = summarizeFamily(tf, family, coins, blockName);
    all.push(out);
    console.log(`\n=== ${tf} ${family} block=${blockName} coins=${coins.join(',')} variants=${out.rows.length} (${((Date.now() - t0) / 1000).toFixed(1)}s) ===`);
    const scored = out.rows.map(row => {
      const vals = Object.values(row.r);
      const rets = vals.map(x => x.returnPct).sort((a, b) => a - b);
      const passes = vals.filter(x => x.trades >= 10 && x.pf > 1 && x.returnPct > 0 && x.medianTradePct > 0).length;
      return { row, medRet: rets[Math.floor(rets.length / 2)], passes, minTrades: Math.min(...vals.map(x => x.trades)) };
    }).sort((a, b) => (b.passes - a.passes) || (b.medRet - a.medRet));
    for (const s of scored.slice(0, maxShow)) {
      const vals = Object.entries(s.row.r).map(([c, x]) => `${c} tr=${x.trades} ret=${x.returnPct.toFixed(1)} pf=${x.pf.toFixed(2)} med=${x.medianTradePct.toFixed(2)} tpd=${x.tradesPerDay.toFixed(2)}`).join(' | ');
      console.log(`-- ${JSON.stringify(s.row.p)}\n    ${vals}`);
    }
    console.log(`pass all ${coins.length} coins (>=10 trades, PF>1, return>0, median>0): ${scored.filter(s => s.passes === coins.length && s.minTrades >= 10).length} variants`);
    const meds = scored.map(s => s.medRet).sort((a, b) => a - b);
    console.log(`median across coins of variant return: grid median ${meds[Math.floor(meds.length / 2)].toFixed(2)}%`);
  }
  const tag = args.tag ? `_${args.tag}` : '';
  const outFile = path.join(OUT_DIR, `${tf}_${family}_${blocks.join('-')}${tag}.json`);
  fs.writeFileSync(outFile, JSON.stringify(all));
  console.log('\nwrote ' + outFile);
}

main();
