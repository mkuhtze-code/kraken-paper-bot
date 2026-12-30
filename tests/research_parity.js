// Runs the research core (research/core.js) under node for the parity tests.
// Reads {cmd: "constants"} or {cmd: "calc", cases: [...]} or
// {cmd: "day", params, bars15, bars4, start, end, opts} or
// {cmd: "trend_signals", params, bars} as JSON on stdin.
'use strict';
const path = require('path');
const core = require(path.join(__dirname, '..', 'research', 'core.js'));

let input = '';
process.stdin.on('data', function (c) { input += c; });
process.stdin.on('end', function () {
  const req = JSON.parse(input);
  let out;
  if (req.cmd === 'constants') {
    out = {
      TAKER_FEE: core.TAKER_FEE, MAKER_FEE: core.MAKER_FEE, SLIPPAGE: core.SLIPPAGE,
      FUNDING_RATE_ANNUAL: core.FUNDING_RATE_ANNUAL, LIQ_GAP: core.LIQ_GAP,
      LIQ_STOP_FRACTION: core.LIQ_STOP_FRACTION, MAKER_FILL_CANDLES: core.MAKER_FILL_CANDLES,
      STARTING_BALANCE: core.STARTING_BALANCE, QTY_DECIMALS: core.QTY_DECIMALS,
      DAY_CONFIRM_ENTRY_BARS: core.DAY_CONFIRM_ENTRY_BARS, DAY_FRESH_BREAKOUT_4H: core.DAY_FRESH_BREAKOUT_4H,
      DAY_FRESH_WINDOW_15M: core.DAY_FRESH_WINDOW_15M
    };
  } else if (req.cmd === 'calc') {
    out = req.cases.map(function (c) { return core.calcTrade(c); });
  } else if (req.cmd === 'day') {
    out = core.simulateDay(req.params, req.bars15, req.bars4, req.start, req.end, req.opts || {});
  } else if (req.cmd === 'orb') {
    out = core.simulateOrb(req.params, req.series, req.start, req.end, req.opts || {});
  } else if (req.cmd === 'orb_bt') {
    out = core.BT.simulateOrb(req.series, req.params, req.start, req.end, req.opts || {});
  } else if (req.cmd === 'trend_signals') {
    // Compare the precomputed entry/exit arrays with the backtest page engine.
    const p = req.params || {};
    const BT = core.BT;
    const rp = BT.ruleProfile({
      entry_ma: p.entry_ma, exit_ma: p.exit_ma, breakout: p.breakout, slope_lb: p.slope_lb,
      stop_mode: 'atr', stop_value: p.stop_atr, atr_period: p.atr_period, risk_pct: 0.01
    });
    const bars = req.bars.slice().sort(function (a, b) { return a.t - b.t; });
    const W = Math.max(BT.minCandles(rp), rp.exit_ma + 1, (rp.atr_period || 14) + 2);
    const arr = core.trendArrays(bars, rp);
    const step = req.step || 1;
    let checked = 0, bad = 0;
    for (let i = 0; i < bars.length; i += step) {
      const win = bars.slice(Math.max(0, i - W + 1), i + 1);
      const ev = BT.evaluateEntry(win, rp);
      const ex = BT.evaluateExit(win, rp);
      const gate = i >= Math.max(p.entry_ma + p.slope_lb, p.breakout + 1);
      checked++;
      if (gate && ((arr.entryOk[i] === 1) !== ev.ok)) { bad++; }
      if ((arr.exitBroken[i] === 1) !== ex.broken) { bad++; }
      if (ev.ok && Math.abs(arr.entryAtr[i] - ev.atr) > 1e-9) { bad++; }
    }
    out = { checked: checked, bad: bad };
  } else {
    throw new Error('unknown cmd ' + req.cmd);
  }
  process.stdout.write(JSON.stringify(out));
});
