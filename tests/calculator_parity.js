// Runs the shared calculator (docs/loss-calculator.js) under node for the parity test.
// Reads {cases: [...]} as JSON on stdin and writes the result array as JSON.
'use strict';
const pc = require('../docs/loss-calculator.js');
let input = '';
process.stdin.on('data', function (c) { input += c; });
process.stdin.on('end', function () {
  const req = JSON.parse(input);
  process.stdout.write(JSON.stringify((req.cases || []).map(function (c) { return pc.calculate(c); })));
});
