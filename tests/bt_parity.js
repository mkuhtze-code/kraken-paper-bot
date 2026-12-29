// Runs the browser engine (docs/backtest-engine.js) under node for the parity test.
// Reads {docs, params, start, end} as JSON on stdin, writes the result as JSON.
'use strict';
const path = require('path');
const BT = require(path.join(__dirname, '..', 'docs', 'backtest-engine.js'));

let input = '';
process.stdin.on('data', (c) => { input += c; });
process.stdin.on('end', () => {
  const req = JSON.parse(input);
  const series = req.docs.map((d) => BT.decodeSeries(d));
  const res = BT.simulate(series, req.params, req.start, req.end);
  process.stdout.write(JSON.stringify({
    stats: res.stats,
    trades: res.trades.map((t) => ({
      symbol: t.symbol, entry_t: t.entry_t, exit_t: t.exit_t, entry_price: t.entry_price,
      exit_price: t.exit_price, qty: t.qty, pnl: t.pnl, fees: t.fees, exit_kind: t.exit_kind, stop: t.stop
    })),
    curve: res.curve
  }));
});
