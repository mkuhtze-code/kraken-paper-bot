// Runs the research core (research/core.js) under node for the parity tests.
// Reads {cmd: "constants"} or {cmd: "calc", cases: [...]} or
// {cmd: "day", params, bars15, bars4, start, end, opts} as JSON on stdin.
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
  } else {
    throw new Error('unknown cmd ' + req.cmd);
  }
  process.stdout.write(JSON.stringify(out));
});
