// Runs the browser search (docs/backtest-search.js + docs/backtest-engine.js)
// under node for the browser/Python search parity test.
// Reads {docs, baseSettings, strategyId, startTs, endTs, maxCandidates, validateTop}
// as JSON on stdin and writes the search result as JSON.
'use strict';
const path = require('path');
const BT = require(path.join(__dirname, '..', 'docs', 'backtest-engine.js'));
const BS = require(path.join(__dirname, '..', 'docs', 'backtest-search.js'));

let input = '';
process.stdin.on('data', (c) => { input += c; });
process.stdin.on('end', () => {
  const req = JSON.parse(input);
  const series = req.docs.map((d) => BT.decodeSeries(d));
  const res = BS.runSearch({
    series: series, baseSettings: req.baseSettings, isOrb: false,
    strategyId: req.strategyId || null, startTs: req.startTs, endTs: req.endTs,
    maxCandidates: req.maxCandidates, validateTop: req.validateTop
  });
  process.stdout.write(JSON.stringify({
    split: res.split, periods: res.periods, cap: res.cap, tried: res.tried,
    incomplete: res.incomplete, stages: res.stages, verdict: res.verdict,
    variedFields: res.variedFields, fixedFields: res.fixedFields,
    base: { settings: res.base.settings, train: res.base.train, folds: res.base.folds, test: res.base.test },
    rows: res.rows.map((r) => ({ key: r.key, settings: r.settings, train: r.train, folds: r.folds, test: r.test }))
  }));
});
